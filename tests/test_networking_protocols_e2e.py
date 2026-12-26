"""Real-network end-to-end tests for all supported networking protocols & security hardening.

Scenarios covered (zero mocks on the wire — real sockets, real TLS, real SOCKS5, real aiohttp):
1. Real IPv6 direct connection (`http://[::1]:<port>`) — WireGuard / Tailscale / public IPv6.
2. Real HTTPS + WSS + subpath (`/gd`) reverse proxy with self-signed TLS cert verification.
3. Real RFC 1928 SOCKS5 proxy tunnel (plain HTTP+WS AND HTTPS+WSS) — EasyTier `--no-tun --socks5`.
4. Tailscale & EasyTier CLI auto-discovery + `serverId` cross-network deduplication.
5. Public-network security hardening (`allowRemotePairing=False`, `isDiscoverEnabled=False`, `429` rate limit, `Secure` cookie).
6. Live VM dual-server simultaneous `NasCluster` test (gated on `FNOS_LIVE_HOST`).
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from server.flow_hub import FlowHub
from server.main import create_app
from server.nas_fs import NasFilesystem, RootSpec
from server.platform_env import PlatformEnv

REPO_ROOT = Path(__file__).resolve().parents[1]
GD3_ROOT = REPO_ROOT / ".upstream" / "Ghost-Downloader-3"
PACK_DIR = REPO_ROOT / "desktop-pack" / "fnos_pack"

OPENSSL_CANDIDATES = [
    shutil.which("openssl"),
    r"C:\Program Files\Git\usr\bin\openssl.exe",
    r"C:\Program Files (x86)\Git\usr\bin\openssl.exe",
]


def _find_openssl() -> str:
    for c in OPENSSL_CANDIDATES:
        if c and Path(c).exists():
            return str(c)
    pytest.skip("openssl binary not found for generating temporary TLS certificate")


def _generate_self_signed_cert(tmp_dir: Path) -> tuple[Path, Path]:
    openssl = _find_openssl()
    cert_path = tmp_dir / "server.crt"
    key_path = tmp_dir / "server.key"
    cfg_path = tmp_dir / "openssl.cnf"
    cfg_path.write_text(
        "[req]\n"
        "distinguished_name = dn\n"
        "x509_extensions = v3_req\n"
        "prompt = no\n"
        "[dn]\n"
        "CN = 127.0.0.1\n"
        "[v3_req]\n"
        "subjectAltName = IP:127.0.0.1,DNS:localhost\n",
        encoding="utf-8",
    )
    res = subprocess.run(
        [
            openssl, "req", "-x509", "-newkey", "rsa:2048",
            "-keyout", str(key_path), "-out", str(cert_path),
            "-days", "1", "-nodes", "-config", str(cfg_path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, f"openssl failed: {res.stderr}"
    return cert_path, key_path


def _run_gd3_subprocess(script: str, extra_env: dict[str, str] | None = None, timeout: int = 45) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    existing_pp = env.get("PYTHONPATH", "")
    pp_parts = [str(GD3_ROOT), str(PACK_DIR.parent)]
    if existing_pp:
        pp_parts.append(existing_pp)
    env["PYTHONPATH"] = os.pathsep.join(pp_parts)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )


class _E2EBridge:
    """Real-wire compatible Bridge for E2E networking protocol verification."""

    version = "4.7.1"
    isReady = True

    def __init__(self, hub: FlowHub, download_dir: Path, token: str, video_file: Path, server_id: str = "e2e-srv-01") -> None:
        self._hub = hub
        self._download_dir = str(download_dir)
        self._token = token
        self._video_file = video_file
        self._server_id = server_id
        self._draft_remote: dict[str, Any] = {"items": [], "outputFolder": self._download_dir}
        self._tasks: dict[str, dict[str, Any]] = {
            "vid-1": {
                "id": "vid-1",
                "name": video_file.name,
                "status": "COMPLETED",
                "fileSize": video_file.stat().st_size,
                "receivedBytes": video_file.stat().st_size,
                "progress": 100.0,
                "speed": 0,
                "outputPath": str(video_file),
                "hasOutputFile": True,
                "isOutputFolder": False,
                "isFileMissing": False,
                "url": "https://example.com/demo.mp4",
            }
        }
        self._hub.setState("tasks", list(self._tasks.values()))
        self._hub.setState("draftRemote", self._draft_remote)

        from types import SimpleNamespace
        from app.models.task import TaskStatus

        fake_task = SimpleNamespace(
            taskId="vid-1",
            name=video_file.name,
            status=TaskStatus.COMPLETED,
            outputPath=str(video_file),
            resolvePath=str(video_file),
        )
        self._taskService = SimpleNamespace(
            taskById=lambda tid: fake_task if tid == "vid-1" else None
        )

    async def requestPeerPair(self, clientName: str, version: str, remote: str) -> dict[str, Any]:
        return {
            "approved": True,
            "token": self._token,
            "hostname": "nas-e2e",
            "version": self.version,
            "serverId": self._server_id,
            "platform": "docker",
        }

    def getTaskOutputPath(self, task_id: str) -> Path | None:
        if task_id == "vid-1":
            return self._video_file
        return None

    def createStreamToken(self, task_id: str, ttl: int = 7200) -> str:
        from server.platform_env import signStreamToken
        return signStreamToken(self._token, task_id, ttl=ttl)

    def verifyStreamToken(self, stream_token: str, task_id: str) -> bool:
        from server.platform_env import verifyStreamToken as _verify
        return _verify(self._token, task_id, stream_token)

    async def call(self, name: str, *args: Any) -> Any:
        if name == "createStreamToken":
            task_id = str(args[0])
            ttl = int(args[1]) if len(args) > 1 else 7200
            return self.createStreamToken(task_id, ttl=ttl)
        if name == "parse":
            urls, *rest = args
            items = [{
                "url": u,
                "name": "parsed-video.mp4",
                "fileSize": 2048,
                "isParsing": False,
                "packId": "http_pack",
                "outputFolder": self._download_dir,
            } for u in (urls if isinstance(urls, list) else [urls])]
            self._draft_remote = {"items": items, "outputFolder": self._download_dir}
            self._hub.setState("draftRemote", self._draft_remote)
            return self._draft_remote
        if name == "clearDraft":
            self._draft_remote = {"items": [], "outputFolder": self._download_dir}
            self._hub.setState("draftRemote", self._draft_remote)
            return None
        return None


def _make_docker_platform_env(tmp_path: Path, downloads: Path, *, password: str = "") -> PlatformEnv:
    data_dir = tmp_path / "config"
    data_dir.mkdir(parents=True, exist_ok=True)
    return PlatformEnv(
        platform="docker",
        uiMode="standalone",
        dataDir=data_dir,
        webHost="127.0.0.1",
        webPort=0,
        authEnabled=bool(password),
        username="admin",
        password=password,
        downloadRoots=(downloads,),
        bundledRuntimesDir=None,
    )


class _LocalSocks5Server:
    """Minimal real RFC 1928 TCP SOCKS5 proxy server (NO AUTH + CONNECT)."""

    def __init__(self) -> None:
        self.proxied_connections = 0
        self._server: asyncio.AbstractServer | None = None
        self.port = 0

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _pipe(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                writer.write(data)
                await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        remote_writer: asyncio.StreamWriter | None = None
        try:
            ver, nmethods = await reader.readexactly(2)
            if ver != 0x05:
                return
            await reader.readexactly(nmethods)
            writer.write(b"\x05\x00")
            await writer.drain()

            ver, cmd, _rsv, atyp = await reader.readexactly(4)
            if ver != 0x05 or cmd != 0x01:
                writer.write(b"\x05\x07\x00\x01\x00\x00\x00\x00\x00\x00")
                await writer.drain()
                return

            if atyp == 0x01:
                host = socket.inet_ntop(socket.AF_INET, await reader.readexactly(4))
            elif atyp == 0x04:
                host = socket.inet_ntop(socket.AF_INET6, await reader.readexactly(16))
            elif atyp == 0x03:
                dlen = (await reader.readexactly(1))[0]
                host = (await reader.readexactly(dlen)).decode("utf-8")
            else:
                writer.write(b"\x05\x08\x00\x01\x00\x00\x00\x00\x00\x00")
                await writer.drain()
                return
            (port,) = struct.unpack("!H", await reader.readexactly(2))

            remote_reader, remote_writer = await asyncio.open_connection(host, port)
            self.proxied_connections += 1
            writer.write(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
            await writer.drain()

            await asyncio.gather(
                self._pipe(reader, remote_writer),
                self._pipe(remote_reader, writer),
                return_exceptions=True,
            )
        except Exception:
            pass
        finally:
            for w in (writer, remote_writer):
                if w is not None:
                    try:
                        w.close()
                    except Exception:
                        pass


@pytest.mark.asyncio
async def test_e2e_ipv6_direct_connection(tmp_path: Path) -> None:
    """Scenario 1: Real IPv6 [::1] direct connection (/discover, WS, roots, streamToken, Range 206)."""
    if not socket.has_ipv6:
        pytest.skip("IPv6 not supported on this host")

    from app.config.cfg import cfg

    downloads = tmp_path / "downloads"
    downloads.mkdir()
    video_bytes = b"IPv6-VIDEO-STREAM-PAYLOAD-" * 64
    video_file = downloads / "ipv6_demo.mp4"
    video_file.write_bytes(video_bytes)

    token = "ipv6-e2e-token-123456"
    old_token = cfg.peerLinkToken.value
    old_sid = cfg.serverId.value
    cfg.set(cfg.peerLinkToken, token, save=False)
    cfg.set(cfg.serverId, "srv-ipv6-001", save=False)

    hub = FlowHub(progressInterval=0.0)
    nas_fs = NasFilesystem([RootSpec(path=downloads, source="mount")], defaultFolder=downloads)
    bridge = _E2EBridge(hub, downloads, token, video_file, server_id="srv-ipv6-001")
    app = create_app(bridge=bridge, flowHub=hub, nasFs=nas_fs, platformEnv=_make_docker_platform_env(tmp_path, downloads))

    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "::1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]

        script = f"""
        import asyncio, sys, urllib.request
        from pathlib import Path
        from PySide6.QtWidgets import QApplication
        from app.models.pack import PackManifest
        from app.loader import loadManifest
        from fnos_pack.client import _httpRequestAsync, Endpoint
        from fnos_pack.config import ServerProfile
        import json

        app = QApplication.instance() or QApplication(sys.argv)
        pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
        url = "http://[::1]:{port}"

        async def run():
            ep = Endpoint.parse(url)
            assert ep.isIpv6 and ep.host == "::1" and ep.port == {port}, ep

            st_code, raw_body = await _httpRequestAsync(ep, "GET", "/discover", timeout=4.0)
            info = json.loads(raw_body.decode("utf-8"))
            assert st_code == 200 and info["platform"] == "docker" and info["serverId"] == "srv-ipv6-001", (st_code, info)

            prof = ServerProfile(id="srv_v6", name="IPv6 NAS", url=url, token={token!r}, autoConnect=False)
            pack.cluster.addServer(prof, select=True)
            client = pack.cluster.clientById("srv_v6")
            await client.connect()
            for _ in range(50):
                if client.isConnected:
                    break
                await asyncio.sleep(0.05)
            assert client.isConnected, client.statusText
            assert client.remotePlatform == "docker", client.remotePlatform
            assert len(client.tasks) == 1 and client.tasks[0].remoteId == "vid-1"

            roots = await client.fetchRoots()
            assert roots.get("defaultRoot") == {str(downloads)!r}, roots

            st = await client.fetchStreamToken("vid-1")
            assert st and "." in st, st
            s_url = client.streamUrl("vid-1", st)
            assert "?st=" in s_url and "[::1]" in s_url and {token!r} not in s_url, s_url

            req = urllib.request.Request(s_url, headers={{"Range": "bytes=0-63"}})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({{}}))
            with opener.open(req, timeout=5) as resp:
                assert resp.status == 206, resp.status
                chunk = resp.read()
                assert chunk == {video_bytes[:64]!r}, chunk

            await client.disconnect()
            print("IPV6_E2E_OK")

        asyncio.run(run())
        """
        res = await asyncio.to_thread(_run_gd3_subprocess, script)
        assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        assert "IPV6_E2E_OK" in res.stdout
    finally:
        await runner.cleanup()
        cfg.set(cfg.peerLinkToken, old_token, save=False)
        cfg.set(cfg.serverId, old_sid, save=False)


@pytest.mark.asyncio
async def test_e2e_https_wss_subpath_reverse_proxy(tmp_path: Path) -> None:
    """Scenario 2: Real HTTPS + WSS + /gd subpath reverse proxy with TLS cert verification."""
    from app.config.cfg import cfg

    cert_path, key_path = _generate_self_signed_cert(tmp_path)
    ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

    downloads = tmp_path / "downloads"
    downloads.mkdir()
    video_bytes = b"HTTPS-WSS-SUBPATH-STREAM-" * 64
    video_file = downloads / "tls_demo.mp4"
    video_file.write_bytes(video_bytes)

    token = "tls-subpath-token-987654"
    old_token = cfg.peerLinkToken.value
    old_sid = cfg.serverId.value
    cfg.set(cfg.peerLinkToken, token, save=False)
    cfg.set(cfg.serverId, "srv-tls-001", save=False)

    hub = FlowHub(progressInterval=0.0)
    nas_fs = NasFilesystem([RootSpec(path=downloads, source="mount")], defaultFolder=downloads)
    bridge = _E2EBridge(hub, downloads, token, video_file, server_id="srv-tls-001")
    inner_app = create_app(bridge=bridge, flowHub=hub, nasFs=nas_fs, platformEnv=_make_docker_platform_env(tmp_path, downloads))

    # Mount under /gd subpath (simulating Nginx/Caddy/Tailscale Serve subpath reverse proxy)
    outer_app = web.Application()
    outer_app.add_subapp("/gd", inner_app)

    runner = web.AppRunner(outer_app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=ssl_ctx)
        await site.start()
        tls_port = site._server.sockets[0].getsockname()[1]

        script = f"""
        import asyncio, ssl, sys, urllib.request
        from pathlib import Path
        from PySide6.QtWidgets import QApplication
        from app.models.pack import PackManifest
        from app.loader import loadManifest
        from fnos_pack.client import _httpRequestAsync, Endpoint
        from fnos_pack.config import ServerProfile
        import json

        app = QApplication.instance() or QApplication(sys.argv)
        pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
        url = "https://127.0.0.1:{tls_port}/gd"
        ep = Endpoint.parse(url)

        async def run():
            # 1. allowInsecureTls=False MUST reject self-signed cert
            rejected_err = None
            try:
                await _httpRequestAsync(ep, "GET", "/discover", timeout=3.0, allowInsecureTls=False)
            except Exception as exc:
                rejected_err = exc
            assert rejected_err is not None, "Expected TLS rejection for self-signed cert when allowInsecureTls=False"

            strict_prof = ServerProfile(
                id="srv_tls_strict", name="Strict TLS", url=url, token={token!r},
                autoConnect=False, allowInsecureTls=False,
            )
            pack.cluster.addServer(strict_prof, select=True)
            strict_client = pack.cluster.clientById("srv_tls_strict")
            await strict_client.connect()
            await asyncio.sleep(0.6)
            assert not strict_client.isConnected, "Strict TLS must not connect to self-signed cert"
            await strict_client.disconnect()

            # 2. allowInsecureTls=True MUST succeed over HTTPS + WSS + /gd subpath
            st_code, raw_body = await _httpRequestAsync(ep, "GET", "/discover", timeout=4.0, allowInsecureTls=True)
            info = json.loads(raw_body.decode("utf-8"))
            assert st_code == 200 and info["serverId"] == "srv-tls-001" and info["platform"] == "docker", (st_code, info)

            ok_prof = ServerProfile(
                id="srv_tls_ok", name="Reverse Proxy NAS", url=url, token={token!r},
                autoConnect=False, allowInsecureTls=True,
            )
            pack.cluster.addServer(ok_prof, select=True)
            client = pack.cluster.clientById("srv_tls_ok")
            await client.connect()
            for _ in range(50):
                if client.isConnected:
                    break
                await asyncio.sleep(0.05)
            assert client.isConnected, f"WSS connect failed: {{client.statusText}}"

            roots = await client.fetchRoots()
            assert roots.get("defaultRoot") == {str(downloads)!r}, roots

            await client.parseUrls(["https://example.com/file.mp4"])
            for _ in range(30):
                if client.draftState.get("items"):
                    break
                await asyncio.sleep(0.05)
            assert len(client.draftState["items"]) == 1, client.draftState

            st = await client.fetchStreamToken("vid-1")
            assert st and "." in st, st
            s_url = client.streamUrl("vid-1", st)
            assert s_url.startswith("https://127.0.0.1:{tls_port}/gd/api/tasks/vid-1/stream?st="), s_url

            ctx = ssl._create_unverified_context()
            req = urllib.request.Request(s_url, headers={{"Range": "bytes=0-63"}})
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({{}}),
                urllib.request.HTTPSHandler(context=ctx),
            )
            with opener.open(req, timeout=5) as resp:
                assert resp.status == 206, resp.status
                assert resp.read() == {video_bytes[:64]!r}

            await client.disconnect()
            print("HTTPS_WSS_SUBPATH_E2E_OK")

        asyncio.run(run())
        """
        res = await asyncio.to_thread(_run_gd3_subprocess, script)
        assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        assert "HTTPS_WSS_SUBPATH_E2E_OK" in res.stdout
    finally:
        await runner.cleanup()
        cfg.set(cfg.peerLinkToken, old_token, save=False)
        cfg.set(cfg.serverId, old_sid, save=False)


@pytest.mark.asyncio
async def test_e2e_socks5_proxy_tunnel_http_ws_and_https_wss(tmp_path: Path) -> None:
    """Scenario 3: Real RFC 1928 SOCKS5 proxy tunnel for BOTH HTTP+WS and HTTPS+WSS."""
    from app.config.cfg import cfg

    cert_path, key_path = _generate_self_signed_cert(tmp_path)
    ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ssl_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

    downloads = tmp_path / "downloads"
    downloads.mkdir()
    video_file = downloads / "socks_demo.mp4"
    video_file.write_bytes(b"SOCKS5-VIDEO-DATA" * 32)

    token = "socks5-e2e-token-555555"
    old_token = cfg.peerLinkToken.value
    old_sid = cfg.serverId.value
    cfg.set(cfg.peerLinkToken, token, save=False)
    cfg.set(cfg.serverId, "srv-socks-001", save=False)

    hub = FlowHub(progressInterval=0.0)
    nas_fs = NasFilesystem([RootSpec(path=downloads, source="mount")], defaultFolder=downloads)
    bridge = _E2EBridge(hub, downloads, token, video_file, server_id="srv-socks-001")
    app = create_app(bridge=bridge, flowHub=hub, nasFs=nas_fs, platformEnv=_make_docker_platform_env(tmp_path, downloads))

    socks5 = _LocalSocks5Server()
    await socks5.start()
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        http_site = web.TCPSite(runner, "127.0.0.1", 0)
        await http_site.start()
        http_port = http_site._server.sockets[0].getsockname()[1]

        tls_site = web.TCPSite(runner, "127.0.0.1", 0, ssl_context=ssl_ctx)
        await tls_site.start()
        tls_port = tls_site._server.sockets[0].getsockname()[1]

        script = f"""
        import asyncio, sys
        from pathlib import Path
        from PySide6.QtWidgets import QApplication
        from app.models.pack import PackManifest
        from app.loader import loadManifest
        from fnos_pack.client import _httpRequestAsync, Endpoint
        from fnos_pack.config import ServerProfile
        import json

        app = QApplication.instance() or QApplication(sys.argv)
        pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
        proxy = "127.0.0.1:{socks5.port}"

        async def run():
            # Part A: Plain HTTP + WS over SOCKS5
            http_url = "http://127.0.0.1:{http_port}"
            st1, body1 = await _httpRequestAsync(Endpoint.parse(http_url), "GET", "/discover", timeout=4.0, socks5Proxy=proxy)
            info = json.loads(body1.decode("utf-8"))
            assert st1 == 200 and info["serverId"] == "srv-socks-001", (st1, info)

            prof_http = ServerProfile(
                id="srv_s5_http", name="EasyTier HTTP", url=http_url, token="",
                autoConnect=False, socks5Proxy=proxy,
            )
            pack.cluster.addServer(prof_http, select=True)
            c1 = pack.cluster.clientById("srv_s5_http")
            paired = await c1.requestPair(http_url, clientName="pytest-s5", timeout=5.0, socks5Proxy=proxy)
            assert paired.get("approved") is True and paired.get("token") == {token!r}, paired

            pack.cluster.updateServer("srv_s5_http", token=paired["token"])
            await c1.connect()
            for _ in range(50):
                if c1.isConnected:
                    break
                await asyncio.sleep(0.05)
            assert c1.isConnected, c1.statusText
            roots = await c1.fetchRoots()
            assert roots.get("defaultRoot") == {str(downloads)!r}, roots
            await c1.parseUrls(["https://example.com/s5-a.mp4"])
            for _ in range(30):
                if c1.draftState.get("items"):
                    break
                await asyncio.sleep(0.05)
            assert len(c1.draftState["items"]) == 1
            await c1.disconnect()

            # Part B: HTTPS + WSS over SOCKS5
            tls_url = "https://127.0.0.1:{tls_port}"
            st2, body2 = await _httpRequestAsync(Endpoint.parse(tls_url), "GET", "/discover", timeout=4.0, allowInsecureTls=True, socks5Proxy=proxy)
            info2 = json.loads(body2.decode("utf-8"))
            assert st2 == 200 and info2["serverId"] == "srv-socks-001", (st2, info2)

            prof_tls = ServerProfile(
                id="srv_s5_tls", name="EasyTier HTTPS", url=tls_url, token={token!r},
                autoConnect=False, allowInsecureTls=True, socks5Proxy=proxy,
            )
            pack.cluster.addServer(prof_tls, select=True)
            c2 = pack.cluster.clientById("srv_s5_tls")
            await c2.connect()
            for _ in range(50):
                if c2.isConnected:
                    break
                await asyncio.sleep(0.05)
            assert c2.isConnected, f"HTTPS+WSS over SOCKS5 failed: {{c2.statusText}}"
            roots2 = await c2.fetchRoots()
            assert roots2.get("defaultRoot") == {str(downloads)!r}, roots2
            st = await c2.fetchStreamToken("vid-1")
            assert st and "." in st, st
            await c2.disconnect()

            print("SOCKS5_E2E_OK")

        asyncio.run(run())
        """
        res = await asyncio.to_thread(_run_gd3_subprocess, script)
        assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        assert "SOCKS5_E2E_OK" in res.stdout
        # Must have genuinely routed HTTP + WS + HTTPS + WSS through the SOCKS5 proxy
        assert socks5.proxied_connections >= 6, f"Expected >=6 SOCKS5 proxied connections, got {socks5.proxied_connections}"
    finally:
        await runner.cleanup()
        await socks5.close()
        cfg.set(cfg.peerLinkToken, old_token, save=False)
        cfg.set(cfg.serverId, old_sid, save=False)


@pytest.mark.asyncio
async def test_e2e_tailscale_and_easytier_discovery_and_dedup(tmp_path: Path) -> None:
    """Scenario 4: Real tailscale/easytier-cli JSON parsing + network tags + serverId deduplication."""
    from app.config.cfg import cfg

    downloads = tmp_path / "downloads"
    downloads.mkdir()
    video_file = downloads / "disc.mp4"
    video_file.write_bytes(b"DISC")

    token = "disc-token-123"
    old_token = cfg.peerLinkToken.value
    old_sid = cfg.serverId.value
    cfg.set(cfg.peerLinkToken, token, save=False)
    cfg.set(cfg.serverId, "srv-dedup-42", save=False)

    hub = FlowHub(progressInterval=0.0)
    nas_fs = NasFilesystem([RootSpec(path=downloads, source="mount")], defaultFolder=downloads)
    bridge = _E2EBridge(hub, downloads, token, video_file, server_id="srv-dedup-42")
    app = create_app(bridge=bridge, flowHub=hub, nasFs=nas_fs, platformEnv=_make_docker_platform_env(tmp_path, downloads))

    # Create real fake CLI shims on PATH so discoverServers() runs its real subprocess + JSON parser
    bin_ts = tmp_path / "bin_ts"
    bin_et = tmp_path / "bin_et"
    bin_both = tmp_path / "bin_both"
    for d in (bin_ts, bin_et, bin_both):
        d.mkdir()

    ts_json = json.dumps({
        "Peer": {
            "node-online": {
                "Online": True,
                "TailscaleIPs": ["127.0.0.1"],
                "DNSName": "nas-ts.tailnet.ts.net.",
            },
            "node-offline": {
                "Online": False,
                "TailscaleIPs": ["100.64.99.99"],
                "DNSName": "offline.tailnet.ts.net.",
            },
        }
    })
    et_json = json.dumps([
        {"ipv4": "10.126.126.1", "hostname": "my-pc", "cost": "Local", "lat_ms": "-"},
        {"ipv4": "127.0.0.1", "hostname": "nas-et", "cost": "p2p", "lat_ms": "12.5"},
    ])
    ts_json_file = tmp_path / "ts.json"
    et_json_file = tmp_path / "et.json"
    ts_json_file.write_text(ts_json, encoding="utf-8")
    et_json_file.write_text(et_json, encoding="utf-8")

    (bin_ts / "tailscale.cmd").write_text(f'@echo off\ntype "{ts_json_file}"\n', encoding="utf-8")
    (bin_et / "easytier-cli.cmd").write_text(f'@echo off\ntype "{et_json_file}"\n', encoding="utf-8")
    (bin_both / "tailscale.cmd").write_text(f'@echo off\ntype "{ts_json_file}"\n', encoding="utf-8")
    (bin_both / "easytier-cli.cmd").write_text(f'@echo off\ntype "{et_json_file}"\n', encoding="utf-8")

    async with TestServer(app) as server:
        port = server.port

        try:
            # 4a. Tailscale only
            script_ts = f"""
            import asyncio
            from pathlib import Path
            import sys
            sys.path.insert(0, str(Path({str(PACK_DIR.parent)!r})))
            from fnos_pack import client as cmod

            # Isolate from real LAN interfaces so we strictly test Tailscale CLI discovery
            cmod._localSubnetCandidates = lambda *a, **kw: []

            async def run():
                found = await cmod.discoverServers(timeout=2.5, ports=({port},))
                assert len(found) == 1, found
                item = found[0]
                assert item["serverId"] == "srv-dedup-42", item
                assert item["network"] == "Tailscale", item
                assert item["platform"] == "docker", item
                print("TAILSCALE_DISC_OK")

            asyncio.run(run())
            """
            res_ts = await asyncio.to_thread(
                _run_gd3_subprocess,
                script_ts,
                {"PATH": f"{bin_ts}{os.pathsep}{os.environ.get('PATH', '')}"},
            )
            assert res_ts.returncode == 0, f"STDOUT:\n{res_ts.stdout}\nSTDERR:\n{res_ts.stderr}"
            assert "TAILSCALE_DISC_OK" in res_ts.stdout

            # 4b. EasyTier only (verifies cost & latMs passthrough)
            script_et = f"""
            import asyncio
            from pathlib import Path
            import sys
            sys.path.insert(0, str(Path({str(PACK_DIR.parent)!r})))
            from fnos_pack import client as cmod

            cmod._localSubnetCandidates = lambda *a, **kw: []

            async def run():
                found = await cmod.discoverServers(timeout=2.5, ports=({port},))
                assert len(found) == 1, found
                item = found[0]
                assert item["serverId"] == "srv-dedup-42", item
                assert item["network"] == "EasyTier", item
                assert item.get("cost") == "p2p", item
                assert str(item.get("latMs")) == "12.5", item
                print("EASYTIER_DISC_OK")

            asyncio.run(run())
            """
            res_et = await asyncio.to_thread(
                _run_gd3_subprocess,
                script_et,
                {"PATH": f"{bin_et}{os.pathsep}{os.environ.get('PATH', '')}"},
            )
            assert res_et.returncode == 0, f"STDOUT:\n{res_et.stdout}\nSTDERR:\n{res_et.stderr}"
            assert "EASYTIER_DISC_OK" in res_et.stdout

            # 4c. Both Tailscale + EasyTier pointing to same serverId -> deduplicated to 1!
            script_both = f"""
            import asyncio
            from pathlib import Path
            import sys
            sys.path.insert(0, str(Path({str(PACK_DIR.parent)!r})))
            from fnos_pack import client as cmod

            cmod._localSubnetCandidates = lambda *a, **kw: []

            async def run():
                found = await cmod.discoverServers(timeout=2.5, ports=({port},))
                assert len(found) == 1, f"Expected deduplicated single entry, got {{found}}"
                assert found[0]["serverId"] == "srv-dedup-42", found[0]
                print("DEDUP_DISC_OK")

            asyncio.run(run())
            """
            res_both = await asyncio.to_thread(
                _run_gd3_subprocess,
                script_both,
                {"PATH": f"{bin_both}{os.pathsep}{os.environ.get('PATH', '')}"},
            )
            assert res_both.returncode == 0, f"STDOUT:\n{res_both.stdout}\nSTDERR:\n{res_both.stderr}"
            assert "DEDUP_DISC_OK" in res_both.stdout
        finally:
            cfg.set(cfg.peerLinkToken, old_token, save=False)
            cfg.set(cfg.serverId, old_sid, save=False)


@pytest.mark.asyncio
async def test_e2e_public_network_security_hardening(tmp_path: Path) -> None:
    """Scenario 5: Public-network defense-in-depth (allowRemotePairing, isDiscoverEnabled, 429, Secure cookie)."""
    from aiohttp.test_utils import TestClient
    from app.config.cfg import cfg

    downloads = tmp_path / "downloads"
    downloads.mkdir()
    video_file = downloads / "sec.mp4"
    video_file.write_bytes(b"SEC")

    token = "sec-token-777"
    old_token = cfg.peerLinkToken.value
    old_pair = cfg.allowRemotePairing.value
    old_disc = cfg.isDiscoverEnabled.value
    cfg.set(cfg.peerLinkToken, token, save=False)
    cfg.set(cfg.allowRemotePairing, False, save=False)
    cfg.set(cfg.isDiscoverEnabled, False, save=False)

    hub = FlowHub(progressInterval=0.0)
    nas_fs = NasFilesystem([RootSpec(path=downloads, source="mount")], defaultFolder=downloads)
    bridge = _E2EBridge(hub, downloads, token, video_file, server_id="srv-sec-01")
    app = create_app(
        bridge=bridge,
        flowHub=hub,
        nasFs=nas_fs,
        platformEnv=_make_docker_platform_env(tmp_path, downloads, password="super-secret-password"),
    )

    try:
        async with TestClient(TestServer(app)) as cli:
            # 1. isDiscoverEnabled=False -> 404
            r_disc = await cli.get("/discover")
            assert r_disc.status == 404

            # 2. allowRemotePairing=False -> public IP 8.8.8.8 blocked with 403
            r_pub = await cli.post(
                "/api/peer/pair",
                json={"clientName": "attacker", "version": "1.0"},
                headers={"X-Forwarded-For": "8.8.8.8"},
            )
            assert r_pub.status == 403

            # 3. Tailscale CGNAT 100.64.1.2 is allowed through private/Tailscale check
            r_ts = await cli.post(
                "/api/peer/pair",
                json={"clientName": "my-laptop", "version": "4.7.1"},
                headers={"X-Forwarded-For": "100.64.1.2"},
            )
            assert r_ts.status == 200
            data_ts = await r_ts.json()
            assert data_ts.get("approved") is True, data_ts

            # 4. Brute-force 10 failed logins -> locks out with 429
            for i in range(10):
                r_bad = await cli.post(
                    "/api/auth/login",
                    json={"username": "admin", "password": f"wrong-{i}"},
                    headers={"X-Forwarded-For": "203.0.113.9"},
                )
                assert r_bad.status in (401, 429)
            r_locked = await cli.post(
                "/api/auth/login",
                json={"username": "admin", "password": "super-secret-password"},
                headers={"X-Forwarded-For": "203.0.113.9"},
            )
            assert r_locked.status == 429

            # 5. Valid login behind HTTPS reverse proxy sets Secure cookie
            r_ok = await cli.post(
                "/api/auth/login",
                json={"username": "admin", "password": "super-secret-password"},
                headers={"X-Forwarded-For": "198.51.100.5", "X-Forwarded-Proto": "https"},
            )
            assert r_ok.status == 200
            set_cookie = r_ok.headers.get("Set-Cookie", "")
            assert "gd_session=" in set_cookie and "Secure" in set_cookie and "HttpOnly" in set_cookie, set_cookie
    finally:
        cfg.set(cfg.peerLinkToken, old_token, save=False)
        cfg.set(cfg.allowRemotePairing, old_pair, save=False)
        cfg.set(cfg.isDiscoverEnabled, old_disc, save=False)


def test_e2e_live_vm_dual_server_cluster() -> None:
    """Scenario 6: Live VM dual-server NasCluster (fnOS .fpk :14371 + Docker NAS :18080)."""
    live_host = os.environ.get("FNOS_LIVE_HOST", "").strip()
    if not live_host:
        pytest.skip("Set FNOS_LIVE_HOST (e.g. 192.168.241.131) to run live VM dual-server cluster test")

    fnos_token = os.environ.get("FNOS_LIVE_FNOS_TOKEN", "").strip()
    docker_token = os.environ.get("FNOS_LIVE_DOCKER_TOKEN", "").strip()

    script = f"""
    import asyncio, sys
    from pathlib import Path
    from PySide6.QtWidgets import QApplication
    from app.models.pack import PackManifest
    from app.loader import loadManifest
    from fnos_pack.client import _probeDiscoverHost
    from fnos_pack.config import ServerProfile

    app = QApplication.instance() or QApplication(sys.argv)
    pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))

    fnos_url = "http://{live_host}:14371"
    docker_url = "http://{live_host}:18080"

    async def run():
        d_fnos = await _probeDiscoverHost("{live_host}", 14371, timeout=4.0)
        d_docker = await _probeDiscoverHost("{live_host}", 18080, timeout=4.0)
        assert d_fnos is not None and d_fnos["platform"] == "fnos", d_fnos
        assert d_docker is not None and d_docker["platform"] == "docker" and d_docker.get("serverId"), d_docker
        assert d_fnos.get("hostname") != d_docker.get("hostname") or d_fnos.get("serverId") != d_docker.get("serverId")

        # Register both servers simultaneously in NasCluster
        p1 = ServerProfile(id="live_fnos", name="飞牛 fnOS", url=fnos_url, token={fnos_token!r}, platform="fnos", autoConnect=False)
        p2 = ServerProfile(id="live_docker", name="Docker NAS", url=docker_url, token={docker_token!r}, platform="docker", serverId=d_docker["serverId"], autoConnect=False)
        pack.cluster.addServer(p1, select=True)
        pack.cluster.addServer(p2, select=False)
        assert pack.cluster.isMultiServer is True

        c1 = pack.cluster.clientById("live_fnos")
        c2 = pack.cluster.clientById("live_docker")
        assert c1 is not None and c2 is not None

        if {bool(fnos_token)!r} and {bool(docker_token)!r}:
            await asyncio.gather(c1.connect(), c2.connect())
            for _ in range(60):
                if c1.isConnected and c2.isConnected:
                    break
                await asyncio.sleep(0.05)
            assert c1.isConnected, f"fnOS connect failed: {{c1.statusText}}"
            assert c2.isConnected, f"Docker connect failed: {{c2.statusText}}"
            assert c1.remotePlatform == "fnos", c1.remotePlatform
            assert c2.remotePlatform == "docker", c2.remotePlatform
            r1 = await c1.fetchRoots()
            r2 = await c2.fetchRoots()
            assert r1.get("roots") and r2.get("roots"), (r1, r2)
            st2 = await c2.fetchStreamToken("live-smoke")
            assert st2 and "." in st2, st2
            await asyncio.gather(c1.disconnect(), c2.disconnect())
            print("LIVE_VM_DUAL_FULL_CONNECTED_OK")
        else:
            print("LIVE_VM_DUAL_DISCOVER_CLUSTER_OK")

    asyncio.run(run())
    """
    res = _run_gd3_subprocess(script, timeout=45)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert ("LIVE_VM_DUAL_FULL_CONNECTED_OK" in res.stdout) or ("LIVE_VM_DUAL_DISCOVER_CLUSTER_OK" in res.stdout)
