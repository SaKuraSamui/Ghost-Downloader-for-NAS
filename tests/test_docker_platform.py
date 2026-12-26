"""Tests for unified fnOS + Docker NAS platform detection, mount roots, cookie auth, /api/health & WebUI video stream."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from server.flow_hub import FlowHub
from server.main import build_default_nas_fs, create_app, create_peer_app
from server.platform_env import (
    SESSION_COOKIE_NAME,
    SessionAuth,
    detectPlatform,
    getPlatformEnv,
    parseRootList,
)


def test_platform_detection_and_env_resolution(tmp_path: Path) -> None:
    # Explicit GD_PLATFORM wins over everything
    assert detectPlatform({"GD_PLATFORM": "docker", "TRIM_PKGVAR": "/var/fnos"}, hasDockerEnv=False) == "docker"
    assert detectPlatform({"GD_PLATFORM": "fnos"}, hasDockerEnv=True) == "fnos"

    # TRIM_PKGVAR / TRIM_APPDEST -> fnos
    assert detectPlatform({"TRIM_PKGVAR": "/vol1/@appdata/gd"}, hasDockerEnv=False) == "fnos"

    # /.dockerenv -> docker
    assert detectPlatform({}, hasDockerEnv=True) == "docker"

    # Docker env vars without TRIM_* -> docker
    assert detectPlatform({"GD_DOWNLOAD_ROOTS": "/downloads"}, hasDockerEnv=False) == "docker"
    assert detectPlatform({"GD_PASSWORD": "secret"}, hasDockerEnv=False) == "docker"

    # Bare dev env -> fnos (backward-compatible default)
    assert detectPlatform({}, hasDockerEnv=False) == "fnos"

    # parseRootList supports comma and os.pathsep without breaking Windows drive letters
    d1, d2 = tmp_path / "dl1", tmp_path / "dl2"
    parsed = parseRootList(f"{d1},{d2}")
    assert parsed == (d1, d2)

    # getPlatformEnv in Docker mode
    env = getPlatformEnv(
        {
            "GD_PLATFORM": "docker",
            "GD_DATA_DIR": str(tmp_path / "cfg"),
            "GD_DOWNLOAD_ROOTS": f"{d1},{d2}",
            "GD_WEB_PORT": "9090",
            "GD_USERNAME": "nasadmin",
            "GD_PASSWORD": "pw!",
        },
        hasDockerEnv=False,
    )
    assert env.platform == "docker"
    assert env.uiMode == "standalone"
    assert env.webHost == "0.0.0.0"
    assert env.webPort == 9090
    assert env.authEnabled is True
    assert env.username == "nasadmin"
    assert env.downloadRoots == (d1, d2)


def test_docker_nas_fs_mount_roots_and_traversal_protection(tmp_path: Path) -> None:
    dl1 = tmp_path / "downloads"
    dl2 = tmp_path / "media"
    dl2.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()

    env = getPlatformEnv(
        {"GD_PLATFORM": "docker", "GD_DOWNLOAD_ROOTS": f"{dl1},{dl2}"},
        hasDockerEnv=False,
    )
    nas_fs = build_default_nas_fs(env)
    assert dl1.is_dir()  # auto-created default mount root

    info = nas_fs.listRoots()
    assert len(info["roots"]) == 2
    assert all(r["source"] == "mount" for r in info["roots"])
    assert info["roots"][0]["isDefault"] is True
    assert info["roots"][0]["writable"] is True
    assert info["roots"][0]["freeBytes"] is not None
    assert nas_fs.isPathAllowed(dl1) is True
    assert nas_fs.isPathAllowed(dl2) is True
    assert nas_fs.isPathAllowed(outside) is False


@pytest.mark.asyncio
async def test_docker_no_password_mode_open_access_and_health(tmp_path: Path) -> None:
    dl = tmp_path / "downloads"
    dl.mkdir()
    env = getPlatformEnv({"GD_PLATFORM": "docker", "GD_DOWNLOAD_ROOTS": str(dl)}, hasDockerEnv=False)
    assert env.authEnabled is False

    stub_bridge = SimpleNamespace(version="4.7.1", isReady=True, _taskService=SimpleNamespace(taskById=lambda _: None))
    app = create_app(bridge=stub_bridge, flowHub=FlowHub(progressInterval=0.0), platformEnv=env, startEngine=False)

    async with TestClient(TestServer(app)) as client:
        r_health = await client.get("/api/health")
        assert r_health.status == 200
        data = (await r_health.json())["data"]
        assert data["platform"] == "docker"
        assert data["uiMode"] == "standalone"
        assert data["authRequired"] is False
        assert data["authenticated"] is True
        assert data["version"] == "4.7.1"

        # Protected endpoints accessible without cookie when GD_PASSWORD is not set
        r_roots = await client.get("/api/fs/roots")
        assert r_roots.status == 200
        assert (await r_roots.json())["data"]["roots"][0]["source"] == "mount"


@pytest.mark.asyncio
async def test_docker_cookie_auth_flow_and_webui_video_stream(tmp_path: Path) -> None:
    from app.models.task import TaskStatus

    dl = tmp_path / "downloads"
    dl.mkdir()
    video = dl / "clip.mp4"
    payload = b"ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    video.write_bytes(payload)

    env = getPlatformEnv(
        {
            "GD_PLATFORM": "docker",
            "GD_DOWNLOAD_ROOTS": str(dl),
            "GD_USERNAME": "admin",
            "GD_PASSWORD": "my-strong-password",
        },
        hasDockerEnv=False,
    )
    tasks_map = {
        "vid-1": SimpleNamespace(taskId="vid-1", status=TaskStatus.COMPLETED, outputPath=video, files=[]),
    }
    stub_bridge = SimpleNamespace(
        version="4.7.1",
        isReady=True,
        _taskService=SimpleNamespace(taskById=lambda tid: tasks_map.get(tid)),
    )
    app = create_app(bridge=stub_bridge, flowHub=FlowHub(progressInterval=0.0), platformEnv=env, startEngine=False)

    async with TestClient(TestServer(app)) as client:
        # 1. Unauthenticated /api/health & /api/auth/status allowed, report authRequired=True, authenticated=False
        h0 = (await (await client.get("/api/health")).json())["data"]
        assert h0["platform"] == "docker"
        assert h0["uiMode"] == "standalone"
        assert h0["authRequired"] is True
        assert h0["authenticated"] is False

        s0 = (await (await client.get("/api/auth/status")).json())["data"]
        assert s0["authRequired"] is True and s0["authenticated"] is False

        # 2. Protected routes return 401 before login
        assert (await client.get("/api/fs/roots")).status == 401
        assert (await client.get("/api/tasks/vid-1/stream")).status == 401
        assert (await client.get("/bridge")).status == 401

        # 3. Wrong password rejected with 401
        r_bad = await client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
        assert r_bad.status == 401
        assert (await r_bad.json())["error"]["code"] == "INVALID_CREDENTIALS"

        # 4. Correct login sets HttpOnly gd_session cookie
        r_ok = await client.post("/api/auth/login", json={"username": "admin", "password": "my-strong-password"})
        assert r_ok.status == 200
        assert (await r_ok.json())["data"]["authenticated"] is True
        assert SESSION_COOKIE_NAME in r_ok.cookies
        assert r_ok.cookies[SESSION_COOKIE_NAME]["httponly"]

        # 5. Authenticated requests succeed (health, fs, WS, WebUI video stream 200 & Range 206)
        h1 = (await (await client.get("/api/health")).json())["data"]
        assert h1["authenticated"] is True

        assert (await client.get("/api/fs/roots")).status == 200

        async with client.ws_connect("/bridge") as ws:
            await ws.send_json({"type": "ping", "ts": 123})
            pong = await ws.receive_json()
            assert pong["type"] == "pong"

        r_stream = await client.get("/api/tasks/vid-1/stream")
        assert r_stream.status == 200
        assert r_stream.headers["Content-Type"] == "video/mp4"
        assert await r_stream.read() == payload

        r_range = await client.get("/api/tasks/vid-1/stream", headers={"Range": "bytes=2-7"})
        assert r_range.status == 206
        assert r_range.headers["Content-Range"] == f"bytes 2-7/{len(payload)}"
        assert await r_range.read() == payload[2:8]

        r_head = await client.head("/api/tasks/vid-1/stream")
        assert r_head.status == 200
        assert r_head.headers["Content-Length"] == str(len(payload))

        # 6. Logout clears session -> 401 again
        r_out = await client.post("/api/auth/logout")
        assert r_out.status == 200
        assert (await client.get("/api/fs/roots")).status == 401


@pytest.mark.asyncio
async def test_peer_link_discover_exposes_docker_platform(tmp_path: Path) -> None:
    dl = tmp_path / "downloads"
    dl.mkdir()
    env = getPlatformEnv({"GD_PLATFORM": "docker", "GD_DOWNLOAD_ROOTS": str(dl)}, hasDockerEnv=False)
    stub_bridge = SimpleNamespace(version="4.7.1")
    peer_app = create_peer_app(
        bridge=stub_bridge,
        flowHub=FlowHub(progressInterval=0.0),
        nasFs=build_default_nas_fs(env),
        platformEnv=env,
    )
    async with TestClient(TestServer(peer_app)) as client:
        r = await client.get("/discover")
        assert r.status == 200
        disc = await r.json()
        assert disc["service"] == "ghost-downloader-fnos"
        assert disc["platform"] == "docker"


def test_session_auth_expiry_and_tamper() -> None:
    auth = SessionAuth("admin", "pw", ttl=60)
    tok = auth.issueToken(now=1000)
    assert auth.verifyToken(tok, now=1030) is True
    assert auth.verifyToken(tok, now=1061) is False
    assert auth.verifyToken(tok[:-1] + ("0" if tok[-1] != "0" else "1"), now=1030) is False


def test_docker_symlink_escape_and_readonly_mount_detection(tmp_path: Path) -> None:
    import os
    from server.nas_fs import FsError, NasFilesystem, RootSpec

    dl = tmp_path / "downloads"
    dl.mkdir()
    secret_dir = tmp_path / "config"
    secret_dir.mkdir()
    secret_file = secret_dir / "UserConfig.json"
    secret_file.write_text('{"token":"topsecret"}', encoding="utf-8")

    # 1. Read-only mount error code & message
    ro_dir = tmp_path / "media_ro"
    ro_dir.mkdir()
    fs_ro = NasFilesystem(
        [RootSpec(ro_dir, source="mount"), RootSpec(dl, source="mount")],
        defaultFolder=dl,
        checkWritable=lambda p: p.resolve() == dl.resolve(),
    )
    roots_meta = fs_ro.listRoots()["roots"]
    assert roots_meta[0]["writable"] is False
    assert roots_meta[1]["writable"] is True
    with pytest.raises(FsError) as exc_ro:
        fs_ro.mkdir(str(ro_dir), "sub")
    assert exc_ro.value.code == "READ_ONLY_DIR"
    assert exc_ro.value.status == 403
    assert "PUID/PGID" in exc_ro.value.message

    # 2. Symlink escape blocked in isPathAllowed / resolveDownloadFile / listDir
    link_path = dl / "escape.json"
    try:
        os.symlink(secret_file, link_path)
    except OSError:
        pytest.skip("OS does not allow unprivileged symlink creation")
    assert fs_ro.isPathAllowed(link_path) is False
    with pytest.raises(FsError) as exc_esc:
        fs_ro.resolveDownloadFile(str(link_path))
    assert exc_esc.value.code == "PERMISSION_DENIED"
    entries = fs_ro.listDir(str(dl))["entries"]
    assert all(e["name"] != "escape.json" for e in entries)


@pytest.mark.asyncio
async def test_docker_single_port_peer_link_stream_token_and_hardening(tmp_path: Path) -> None:
    import asyncio
    from app.config.cfg import cfg
    from app.models.task import TaskStatus
    from server.bridge import Bridge
    from server.platform_env import isPrivateIp

    # Tailscale CGNAT & RFC1918 treated as private; public IP is not
    assert isPrivateIp("100.64.0.2") is True
    assert isPrivateIp("192.168.1.10") is True
    assert isPrivateIp("8.8.8.8") is False

    dl = tmp_path / "downloads"
    dl.mkdir()
    video = dl / "movie.mp4"
    video.write_bytes(b"0123456789")

    env = getPlatformEnv(
        {
            "GD_PLATFORM": "docker",
            "GD_DOWNLOAD_ROOTS": str(dl),
            "GD_USERNAME": "admin",
            "GD_PASSWORD": "secret-password",
        },
        hasDockerEnv=False,
    )
    nas_fs = build_default_nas_fs(env)
    hub = FlowHub(progressInterval=0.0)
    bridge = Bridge(hub, loop=asyncio.get_running_loop(), nasFs=nas_fs)
    bridge.start()

    prev_discover = cfg.isDiscoverEnabled.value
    prev_remote_pair = cfg.allowRemotePairing.value
    try:
        assert len(cfg.serverId.value) == 12
        token = cfg.peerLinkToken.value

        # Inject a completed video task for stream/player test
        orig_by_id = bridge._taskService.taskById
        bridge._taskService.taskById = lambda tid: (
            SimpleNamespace(taskId="t-vid", status=TaskStatus.COMPLETED, outputPath=video, files=[])
            if tid == "t-vid"
            else orig_by_id(tid)
        )

        app = create_app(bridge=bridge, flowHub=hub, nasFs=nas_fs, platformEnv=env, startEngine=False)
        async with TestClient(TestServer(app)) as client:
            # 1. Single-port Docker app serves /discover with serverId + platform
            r_disc = await client.get("/discover")
            assert r_disc.status == 200
            disc = await r_disc.json()
            assert disc["platform"] == "docker"
            assert disc["serverId"] == cfg.serverId.value

            # isDiscoverEnabled=False disables /discover with 404
            cfg.set(cfg.isDiscoverEnabled, False, save=False)
            assert (await client.get("/discover")).status == 404
            cfg.set(cfg.isDiscoverEnabled, True, save=False)

            # 2. Single-port Docker app accepts Bearer Peer Link token even when GD_PASSWORD is set
            auth = {"Authorization": f"Bearer {token}", "X-Forwarded-For": "100.64.1.5"}
            assert (await client.get("/api/fs/roots", headers=auth)).status == 200

            # WS over single-port Docker app registers peer with X-Forwarded-For IP
            async with client.ws_connect("/bridge?clientName=RemotePC", headers=auth) as ws:
                msg = await ws.receive_json()
                assert msg["type"] == "state"
                peers = bridge.peerLinkStatus()["connectedPeers"]
                assert len(peers) == 1 and peers[0]["address"] == "100.64.1.5"

            # 3. createStreamToken RPC issues valid single-task ?st= token
            st = await bridge.call("createStreamToken", "t-vid", 600)
            assert (await client.get(f"/api/tasks/t-vid/stream?st={st}")).status == 200
            r_pl = await client.get(f"/api/tasks/t-vid/player?st={st}")
            assert r_pl.status == 200
            pl_html = await r_pl.text()
            assert "./stream?st=" in pl_html and token not in pl_html
            assert "Docker NAS (Ghost Downloader)" in pl_html and "飞牛" not in pl_html

            # Docker fs permission error uses Docker mount wording (not fnOS wording)
            r_outside = await client.get(f"/api/fs/list?path={tmp_path / 'outside_docker'}", headers=auth)
            assert r_outside.status == 403
            assert "Docker 挂载目录" in (await r_outside.json())["error"]["message"]

            # 4. X-Forwarded-Proto: https sets Secure flag on gd_session cookie
            r_login = await client.post(
                "/api/auth/login",
                json={"username": "admin", "password": "secret-password"},
                headers={"X-Forwarded-Proto": "https", "X-Forwarded-For": "10.0.0.5"},
            )
            assert r_login.status == 200
            assert r_login.cookies[SESSION_COOKIE_NAME]["secure"]

            # 5. Auth brute-force lockout: 10 bad attempts -> 429
            bad_hdr = {"X-Forwarded-For": "203.0.113.99"}
            statuses = []
            for _ in range(11):
                r = await client.post("/api/auth/login", json={"username": "admin", "password": "nope"}, headers=bad_hdr)
                statuses.append(r.status)
            assert statuses[:9] == [401] * 9
            assert statuses[9] == 429 and statuses[10] == 429

            # 6. /api/peer/pair remote disable (403 for public IP) + per-minute rate limit (429 on 4th)
            cfg.set(cfg.allowRemotePairing, False, save=False)
            r_pub = await client.post("/api/peer/pair", json={"clientName": "PubPC"}, headers={"X-Forwarded-For": "8.8.8.8"})
            assert r_pub.status == 403
            cfg.set(cfg.allowRemotePairing, True, save=False)

            pair_hdr = {"X-Forwarded-For": "10.0.0.77"}
            for _ in range(3):
                t = asyncio.create_task(client.post("/api/peer/pair", json={"clientName": "LanPC"}, headers=pair_hdr))
                await asyncio.sleep(0.03)
                req = hub.getState("peerPairRequest")
                if req:
                    await bridge.call("approvePeerPair", req["id"], False)
                r_p = await t
                assert r_p.status == 200
                assert (await r_p.json())["serverId"] == cfg.serverId.value
            r_4th = await client.post("/api/peer/pair", json={"clientName": "LanPC"}, headers=pair_hdr)
            assert r_4th.status == 429
    finally:
        cfg.set(cfg.isDiscoverEnabled, prev_discover, save=False)
        cfg.set(cfg.allowRemotePairing, prev_remote_pair, save=False)
        await bridge.astop()
