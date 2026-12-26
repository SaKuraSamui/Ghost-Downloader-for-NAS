"""Tests for NAS <-> PC Peer Link server, pairing, token auth, connectedPeers & remote draft isolation."""
from __future__ import annotations

import asyncio
import socket
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer

from server.bridge import Bridge, BridgeError
from server.flow_hub import FlowHub
from server.main import create_peer_app
from server.nas_fs import NasFilesystem, RootSpec


@pytest.mark.asyncio
async def test_peer_link_discover_pair_auth_ws_and_token_regen(tmp_path: Path) -> None:
    from app.config.cfg import cfg

    share = tmp_path / "downloads"
    share.mkdir()
    nas_fs = NasFilesystem([RootSpec(share, source="share")], defaultFolder=share)
    hub = FlowHub(progressInterval=0.0)
    bridge = Bridge(hub, loop=asyncio.get_running_loop(), nasFs=nas_fs)
    bridge.start()

    try:
        assert cfg.peerLinkToken.value  # auto-generated on startup
        peer_app = create_peer_app(bridge=bridge, flowHub=hub, nasFs=nas_fs)

        async with TestClient(TestServer(peer_app)) as client:
            # 1. GET /discover is unauthenticated and leaks no secrets
            resp = await client.get("/discover")
            assert resp.status == 200
            assert resp.headers.get("Access-Control-Allow-Origin") == "*"
            disc = await resp.json()
            assert disc["service"] == "ghost-downloader-fnos"
            assert disc["protocolVersion"] == 1
            assert disc["serverId"] == cfg.serverId.value and len(disc["serverId"]) == 12
            assert disc["hostname"] == socket.gethostname()
            assert disc["version"] == bridge.version
            assert disc["port"] == int(cfg.peerLinkPort.value)
            assert disc["pairRequired"] is True
            assert "token" not in disc

            # 2. Protected routes reject missing / invalid token with 401
            for method, path in (
                ("POST", "/api/bridge/tasks"),
                ("GET", "/api/fs/roots"),
                ("GET", "/api/fs/list"),
                ("GET", "/api/media/nonexistent"),
            ):
                r = await client.request(method, path)
                assert r.status == 401
                r_bad = await client.request(method, path, headers={"Authorization": "Bearer wrong-token"})
                assert r_bad.status == 401

            # 3. POST /api/peer/pair approve flow + peerPairRequest State Push
            pair_task = asyncio.create_task(
                client.post("/api/peer/pair", json={"clientName": "Allen-PC", "version": "4.7.0"})
            )
            await asyncio.sleep(0.05)
            req_state = hub.getState("peerPairRequest")
            assert req_state is not None
            assert req_state["clientName"] == "Allen-PC"
            assert req_state["version"] == "4.7.0"

            await bridge.call("approvePeerPair", req_state["id"], True)
            pair_resp = await pair_task
            assert pair_resp.status == 200
            pair_data = await pair_resp.json()
            assert pair_data["approved"] is True
            assert pair_data["token"] == cfg.peerLinkToken.value
            assert pair_data["hostname"] == socket.gethostname()
            assert hub.getState("peerPairRequest") is None

            # 4. Reject flow
            reject_task = asyncio.create_task(
                client.post("/api/peer/pair", json={"clientName": "Stranger-PC", "version": "4.7.0"})
            )
            await asyncio.sleep(0.05)
            req_state2 = hub.getState("peerPairRequest")
            assert req_state2 is not None
            await bridge.call("approvePeerPair", req_state2["id"], False)
            rej_data = await (await reject_task).json()
            assert rej_data["approved"] is False
            assert rej_data["token"] is None

            # 5. Authenticated Bearer RPC + FS roots + WS /bridge registering connectedPeers
            token = pair_data["token"]
            auth = {"Authorization": f"Bearer {token}"}

            r_roots = await client.get("/api/fs/roots", headers=auth)
            assert r_roots.status == 200
            assert (await r_roots.json())["data"]["defaultRoot"] == str(share.resolve())

            r_tasks = await client.post("/api/bridge/tasks", json={"args": []}, headers=auth)
            assert r_tasks.status == 200
            assert (await r_tasks.json())["ok"] is True

            async with client.ws_connect("/bridge?clientName=Allen-PC", headers=auth) as ws:
                # Receive initial State Push replay
                first = await ws.receive_json()
                assert first["type"] == "state"

                status = await bridge.call("peerLinkStatus")
                assert len(status["connectedPeers"]) == 1
                assert status["connectedPeers"][0]["clientName"] == "Allen-PC"

                # WS RPC works over Peer Link WS
                await ws.send_json({"type": "req", "id": "p-rpc-1", "name": "packInfos", "args": []})
                res_msg = None
                for _ in range(30):
                    m = await ws.receive_json()
                    if m.get("type") == "res" and m.get("id") == "p-rpc-1":
                        res_msg = m
                        break
                assert res_msg is not None
                assert res_msg["ok"] is True
                assert isinstance(res_msg["data"], list)

                # 6. regeneratePeerLinkToken invalidates old token and closes active peer WS
                new_token = await bridge.call("regeneratePeerLinkToken")
                assert isinstance(new_token, str) and new_token != token
                assert cfg.peerLinkToken.value == new_token

            await asyncio.sleep(0.05)
            assert bridge.peerLinkStatus()["connectedPeers"] == []

            # Old token now rejected, new token accepted
            assert (await client.get("/api/fs/roots", headers=auth)).status == 401
            assert (await client.get("/api/fs/roots", headers={"Authorization": f"Bearer {new_token}"})).status == 200
    finally:
        await bridge.astop()


@pytest.mark.asyncio
async def test_remote_draft_is_isolated_from_main_and_enforces_whitelist(tmp_path: Path) -> None:
    share = tmp_path / "downloads"
    share.mkdir()
    forbidden = tmp_path / "secret_dir"
    forbidden.mkdir()

    nas_fs = NasFilesystem([RootSpec(share, source="share")], defaultFolder=share)
    hub = FlowHub(progressInterval=0.0)
    bridge = Bridge(hub, loop=asyncio.get_running_loop(), nasFs=nas_fs)
    bridge.start()

    try:
        # Remote draft exists independently from main
        assert "remote" in bridge._drafts
        assert hub.getState("draftRemote") is not None

        # setDraftOutputFolder rejects forbidden path on remote draft
        with pytest.raises(BridgeError) as exc:
            await bridge.call("setDraftOutputFolder", str(forbidden), "remote")
        assert exc.value.status == 400

        # Allowed path succeeds on remote draft without affecting main draft
        await bridge.call("setDraftOutputFolder", str(share), "remote")
        remote_draft = await bridge.call("getDraft", "remote")
        main_draft = await bridge.call("getDraft", "main")
        assert Path(remote_draft["outputFolder"]).resolve() == share.resolve()
        assert main_draft["items"] == []

        # subworkerCount (preBlockNum) defaults to cfg.preBlockNum, updates & clamps on remote draft without affecting main
        from app.config.cfg import cfg as _cfg
        assert remote_draft["subworkerCount"] == _cfg.preBlockNum.value
        await bridge.call("setDraftSubworkerCount", 32, "remote")
        assert (await bridge.call("getDraft", "remote"))["subworkerCount"] == 32
        assert (await bridge.call("getDraft", "main"))["subworkerCount"] == _cfg.preBlockNum.value
        await bridge.call("setDraftSubworkerCount", 999, "remote")
        assert (await bridge.call("getDraft", "remote"))["subworkerCount"] == 256
        await bridge.call("setDraftSubworkerCount", 0, "remote")
        assert (await bridge.call("getDraft", "remote"))["subworkerCount"] == 1

        # Internal peer helpers blocked from public RPC
        for blocked in ("registerPeer", "unregisterPeer", "requestPeerPair"):
            with pytest.raises(BridgeError) as exc_b:
                await bridge.call(blocked)
            assert exc_b.value.status == 404
    finally:
        await bridge.astop()


@pytest.mark.asyncio
async def test_peer_link_task_stream_and_player(tmp_path: Path) -> None:
    from types import SimpleNamespace
    from app.config.cfg import cfg
    from app.models.task import TaskStatus

    share = tmp_path / "downloads"
    share.mkdir()
    forbidden = tmp_path / "forbidden"
    forbidden.mkdir()

    video_bytes = b"0123456789ABCDEFGHIJKLMNOP"  # 26 bytes
    allowed_mp4 = share / "demo video.mp4"
    allowed_mp4.write_bytes(video_bytes)
    forbidden_mp4 = forbidden / "secret.mp4"
    forbidden_mp4.write_bytes(video_bytes)

    tasks_map = {
        "ok-mp4": SimpleNamespace(taskId="ok-mp4", status=TaskStatus.COMPLETED, outputPath=allowed_mp4, files=[]),
        "running-mp4": SimpleNamespace(taskId="running-mp4", status=TaskStatus.RUNNING, outputPath=allowed_mp4, files=[]),
        "forbidden-mp4": SimpleNamespace(taskId="forbidden-mp4", status=TaskStatus.COMPLETED, outputPath=forbidden_mp4, files=[]),
    }
    fake_bridge = SimpleNamespace(
        version="4.7.0",
        _taskService=SimpleNamespace(taskById=lambda tid: tasks_map.get(tid)),
    )

    cfg.set(cfg.peerLinkToken, "test-stream-token-123456")
    token = cfg.peerLinkToken.value
    nas_fs = NasFilesystem([RootSpec(share, source="share")], defaultFolder=share)
    hub = FlowHub(progressInterval=0.0)
    peer_app = create_peer_app(bridge=fake_bridge, flowHub=hub, nasFs=nas_fs)

    async with TestClient(TestServer(peer_app)) as client:
        # 1. Missing / wrong token -> 401
        assert (await client.get("/api/tasks/ok-mp4/stream")).status == 401
        assert (await client.get("/api/tasks/ok-mp4/player")).status == 401
        assert (await client.get("/api/tasks/ok-mp4/stream?token=wrong")).status == 401

        # 2. Not found / incomplete / forbidden path
        auth = {"Authorization": f"Bearer {token}"}
        assert (await client.get("/api/tasks/missing/stream", headers=auth)).status == 404
        assert (await client.get("/api/tasks/running-mp4/stream", headers=auth)).status == 409
        assert (await client.get("/api/tasks/forbidden-mp4/stream", headers=auth)).status == 403

        # 3. Full GET 200 via query token
        r_full = await client.get(f"/api/tasks/ok-mp4/stream?token={token}")
        assert r_full.status == 200
        assert r_full.headers["Content-Type"] == "video/mp4"
        assert r_full.headers["Accept-Ranges"] == "bytes"
        assert r_full.headers["Content-Disposition"].startswith("inline;")
        assert await r_full.read() == video_bytes

        # 4. HEAD 200
        r_head = await client.head("/api/tasks/ok-mp4/stream", headers=auth)
        assert r_head.status == 200
        assert r_head.headers["Content-Length"] == str(len(video_bytes))
        assert await r_head.read() == b""

        # 5. Range 206 Partial Content & 416
        r_range = await client.get("/api/tasks/ok-mp4/stream", headers={**auth, "Range": "bytes=4-11"})
        assert r_range.status == 206
        assert r_range.headers["Content-Range"] == f"bytes 4-11/{len(video_bytes)}"
        assert await r_range.read() == video_bytes[4:12]

        r_bad_range = await client.get("/api/tasks/ok-mp4/stream", headers={**auth, "Range": "bytes=999-1000"})
        assert r_bad_range.status == 416

        # 6. HTML5 Player page uses short-lived ?st= token (never leaks master peerLinkToken)
        r_player = await client.get(f"/api/tasks/ok-mp4/player?token={token}")
        assert r_player.status == 200
        assert "text/html" in r_player.headers["Content-Type"]
        html_text = await r_player.text()
        assert "<video" in html_text
        assert "./stream?st=" in html_text
        assert token not in html_text
        assert "demo video.mp4" in html_text
        assert "VLC / PotPlayer" in html_text

        # 7. Short-lived single-task stream token works for target task and rejects other tasks
        from server.platform_env import signStreamToken
        st_ok = signStreamToken(token, "ok-mp4", ttl=300)
        assert (await client.get(f"/api/tasks/ok-mp4/stream?st={st_ok}")).status == 200
        assert (await client.get(f"/api/tasks/ok-mp4/player?st={st_ok}")).status == 200
        st_other = signStreamToken(token, "other-task", ttl=300)
        assert (await client.get(f"/api/tasks/ok-mp4/stream?st={st_other}")).status == 401
        st_expired = signStreamToken(token, "ok-mp4", ttl=60, now=1000)
        assert (await client.get(f"/api/tasks/ok-mp4/stream?st={st_expired}")).status == 401


@pytest.mark.asyncio
async def test_peer_link_settings_pack_settings_and_runtimes_rpc(tmp_path: Path) -> None:
    from app.config.cfg import cfg

    share = tmp_path / "downloads"
    share.mkdir()
    forbidden = tmp_path / "secret"
    forbidden.mkdir()

    nas_fs = NasFilesystem([RootSpec(share, source="share")], defaultFolder=share)
    hub = FlowHub(progressInterval=0.0)
    bridge = Bridge(hub, loop=asyncio.get_running_loop(), nasFs=nas_fs)
    bridge.start()

    prev_pre_block = cfg.preBlockNum.value
    try:
        token = cfg.peerLinkToken.value
        auth = {"Authorization": f"Bearer {token}"}
        peer_app = create_peer_app(bridge=bridge, flowHub=hub, nasFs=nas_fs)

        async with TestClient(TestServer(peer_app)) as client:
            # 1. settings & setSetting (allowed non-path key succeeds; forbidden downloadFolder rejected)
            r_set = await client.post("/api/bridge/setSetting", json={"args": ["preBlockNum", 16]}, headers=auth)
            assert r_set.status == 200
            assert cfg.preBlockNum.value == 16

            r_bad_dir = await client.post("/api/bridge/setSetting", json={"args": ["downloadFolder", str(forbidden)]}, headers=auth)
            assert r_bad_dir.status == 400

            # 2. packUis & packSettings & setPackSetting
            r_uis = await client.post("/api/bridge/packUis", json={"args": []}, headers=auth)
            assert r_uis.status == 200
            uis = (await r_uis.json())["data"]
            assert "bili" in uis and uis["bili"].get("fields")
            assert "settingOptions" in uis["bili"]

            r_ps = await client.post("/api/bridge/packSettings", json={"args": []}, headers=auth)
            assert r_ps.status == 200
            ps = (await r_ps.json())["data"]
            assert "bili" in ps and isinstance(ps["bili"], dict)

            # Pick a boolean pack setting to toggle and restore
            bool_field = next(
                (f for f in uis["bili"]["fields"] if f["type"] == "bool"),
                None,
            )
            if bool_field is not None:
                orig_val = bool_field["value"]
                r_set_ps = await client.post(
                    "/api/bridge/setPackSetting",
                    json={"args": ["bili", bool_field["key"], not orig_val]},
                    headers=auth,
                )
                assert r_set_ps.status == 200
                assert (await r_set_ps.json())["data"] is (not orig_val)
                assert hub.getState("packSettings")["bili"][bool_field["key"]] is (not orig_val)
                await client.post(
                    "/api/bridge/setPackSetting",
                    json={"args": ["bili", bool_field["key"], orig_val]},
                    headers=auth,
                )

            # 3. runtimes & uninstallRuntime
            r_rt = await client.post("/api/bridge/runtimes", json={"args": []}, headers=auth)
            assert r_rt.status == 200
            rt_list = (await r_rt.json())["data"]
            assert isinstance(rt_list, list) and len(rt_list) == 4
            assert all(
                "id" in r and "isAppManaged" in r and "canInstall" in r and "icon" in r and "isRecommended" in r and "path" in r
                for r in rt_list
            )

            r_un = await client.post("/api/bridge/uninstallRuntime", json={"args": ["nonexistent.runtime"]}, headers=auth)
            assert r_un.status == 200
            assert (await r_un.json())["data"] is False
    finally:
        cfg.set(cfg.preBlockNum, prev_pre_block, save=False)
        await bridge.astop()
