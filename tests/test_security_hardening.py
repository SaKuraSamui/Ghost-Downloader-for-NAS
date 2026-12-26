"""Tests for P0/P1 audit security & stability hardening."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from server.bridge import Bridge, BridgeError
from server.flow_hub import FlowHub
from server.main import APP_HTTP_CLIENT, create_app
from server.nas_fs import NasFilesystem


@pytest.mark.asyncio
async def test_port_listener_respects_is_loopback_only_and_rebinds() -> None:
    from app.config.cfg import cfg
    from app.services.coroutine_runner import CoroutineRunner
    from app.services.port_listener import ListenStatus, PortListener

    class DummyListener(PortListener):
        async def _serve(self, reader, writer):
            writer.close()

    loop = asyncio.get_running_loop()
    runner = CoroutineRunner(dispatcher=loop.call_soon, isAlive=None, loop=loop)
    listener = DummyListener(runner)

    prev = cfg.isLoopbackOnly.value
    try:
        cfg.set(cfg.isLoopbackOnly, False, save=False)
        state = await listener._run((0,))
        assert state.status == ListenStatus.LISTENING
        assert listener._boundHost == "0.0.0.0"
        port = state.port

        # Toggle to loopback-only -> _run must rebind to 127.0.0.1 even on same port
        cfg.set(cfg.isLoopbackOnly, True, save=False)
        state2 = await listener._run((port,))
        assert state2.status == ListenStatus.LISTENING
        assert listener._boundHost == "127.0.0.1"
    finally:
        await listener._run(())
        cfg.set(cfg.isLoopbackOnly, prev, save=False)


@pytest.mark.asyncio
async def test_path_whitelist_enforced_for_aria2_browser_and_bridge(tmp_path: Path) -> None:
    import app.services.aria2_rpc as aria2_mod
    import app.services.browser_service as browser_mod
    from app.config.cfg import cfg

    allowed = tmp_path / "downloads"
    allowed.mkdir()
    forbidden = tmp_path / "pkgvar_secret"
    forbidden.mkdir()

    nas_fs = NasFilesystem([allowed])
    hub = FlowHub(progressInterval=0.0)
    bridge = Bridge(hub, loop=asyncio.get_running_loop(), nasFs=nas_fs)
    bridge.start()
    try:
        # Allowed path passes
        folder, _ = aria2_mod.parseTarget({"dir": str(allowed)}, allowed)
        assert folder.resolve() == allowed.resolve()

        # Forbidden path rejected in Aria2 parseTarget
        with pytest.raises(aria2_mod.RpcError):
            aria2_mod.parseTarget({"dir": str(forbidden)}, allowed)

        # Forbidden path rejected in BrowserService toTaskOptions
        with pytest.raises(ValueError):
            browser_mod.toTaskOptions("resource", {"url": "https://example.com/a.bin", "path": str(forbidden)})

        # Forbidden path rejected in Bridge setDraftOutputFolder & setSetting("downloadFolder", ...)
        with pytest.raises(BridgeError) as exc1:
            await bridge.call("setDraftOutputFolder", str(forbidden))
        assert exc1.value.status == 400

        with pytest.raises(BridgeError) as exc2:
            await bridge.call("setSetting", "downloadFolder", str(forbidden))
        assert exc2.value.status == 400

        # Android update RPCs are blocked
        for blocked_name in ("checkUpdate", "downloadUpdate", "applyUpdate"):
            with pytest.raises(BridgeError) as exc:
                await bridge.call(blocked_name)
            assert exc.value.status == 404

        # Aria2 CORS stripped when LAN-exposed without token
        prev_loopback, prev_token = cfg.isLoopbackOnly.value, cfg.aria2RpcToken.value
        try:
            cfg.set(cfg.isLoopbackOnly, False, save=False)
            cfg.set(cfg.aria2RpcToken, "", save=False)
            resp_no_token = aria2_mod.buildHttpResponse(200, b"ok")
            assert b"Access-Control-Allow-Origin: *" not in resp_no_token

            cfg.set(cfg.aria2RpcToken, "supersecret", save=False)
            resp_with_token = aria2_mod.buildHttpResponse(200, b"ok")
            assert b"Access-Control-Allow-Origin: *" in resp_with_token
        finally:
            cfg.set(cfg.isLoopbackOnly, prev_loopback, save=False)
            cfg.set(cfg.aria2RpcToken, prev_token, save=False)
    finally:
        await bridge.astop()


@pytest.mark.asyncio
async def test_media_proxy_blocks_private_redirect_ssrf_and_reuses_session(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()

    upstream = web.Application()

    async def redir_to_loopback(request: web.Request) -> web.StreamResponse:
        raise web.HTTPFound(location="http://127.0.0.1:5666/secret")

    upstream.router.add_get("/redir", redir_to_loopback)
    up_server = TestServer(upstream)
    await up_server.start_server()
    try:
        base = str(up_server.make_url("/")).rstrip("/")

        class StubBridge:
            version = "4.7.0"
            isReady = True
            def resolveMedia(self, token: str):
                return (f"{base}/redir", {}) if token == "tok_redir" else None

        app = create_app(
            bridge=StubBridge(),
            flowHub=FlowHub(progressInterval=0.0),
            nasFs=NasFilesystem([downloads]),
            devAuth=True,
            startEngine=False,
        )
        async with TestClient(TestServer(app)) as client:
            resp = await client.get("/api/media/tok_redir")
            assert resp.status == 403
            body = await resp.json()
            assert body["error"]["code"] == "FORBIDDEN_REDIRECT"
            # Shared ClientSession created & reused
            assert app[APP_HTTP_CLIENT] is not None
        # Closed cleanly on shutdown
        assert app[APP_HTTP_CLIENT].closed is True
    finally:
        await up_server.close()


@pytest.mark.asyncio
async def test_browser_extension_is_disabled_and_blocked(tmp_path: Path) -> None:
    from app.config.cfg import cfg
    from app.services.port_listener import ListenStatus

    assert cfg.isBrowserExtensionEnabled.defaultValue is False

    allowed = tmp_path / "downloads"
    allowed.mkdir()
    nas_fs = NasFilesystem([allowed])
    hub = FlowHub(progressInterval=0.0)
    bridge = Bridge(hub, loop=asyncio.get_running_loop(), nasFs=nas_fs)
    bridge.start()
    try:
        # BrowserService is never started on fnOS
        assert bridge._browserService.listenState.status == ListenStatus.OFF
        assert hub.getState("browserExtension") is None
        assert hub.getState("pairRequest") is None

        # All browser extension RPCs are blocked (404)
        for blocked_name in (
            "browserExtension",
            "regenerateBrowserToken",
            "setBrowserPairApproval",
            "installBrowserExtension",
        ):
            with pytest.raises(BridgeError) as exc:
                await bridge.call(blocked_name)
            assert exc.value.status == 404
    finally:
        await bridge.astop()
