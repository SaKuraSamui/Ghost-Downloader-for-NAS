"""Tests for the zero-SSRF same-origin media proxy (GET /api/media/{token})."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from server.bridge import BridgeError
from server.flow_hub import FlowHub
from server.main import APP_MAX_MEDIA_BYTES, create_app
from server.nas_fs import NasFilesystem


class StubMediaBridge:
    version = "4.5.1-test"
    isReady = True

    def __init__(self) -> None:
        self._media: OrderedDict[str, tuple[str, dict[str, str]]] = OrderedDict()

    def register(self, token: str, url: str, headers: dict[str, str]) -> str:
        self._media[token] = (url, headers)
        return f"./api/media/{token}"

    def resolveMedia(self, token: str) -> tuple[str, dict[str, str]] | None:
        return self._media.get(token)

    async def call(self, name: str, *args: Any) -> Any:
        raise BridgeError("METHOD_NOT_FOUND", f"Unknown bridge method: {name}", status=404)

    def stop(self) -> None:
        pass


def _make_upstream_app() -> web.Application:
    up = web.Application()

    async def cover_jpg(request: web.Request) -> web.Response:
        if request.headers.get("Referer") != "https://www.bilibili.com/":
            return web.Response(status=403, text="Forbidden: missing Referer")
        return web.Response(body=b"\xff\xd8\xff\xe0FAKEJPEG", content_type="image/jpeg")

    async def text_file(request: web.Request) -> web.Response:
        return web.Response(body=b"not an image", content_type="text/plain")

    async def huge_png(request: web.Request) -> web.Response:
        return web.Response(body=b"\x89PNG" + b"0" * 2048, content_type="image/png")

    up.router.add_get("/cover.jpg", cover_jpg)
    up.router.add_get("/not-image.txt", text_file)
    up.router.add_get("/huge.png", huge_png)
    return up


@pytest.mark.asyncio
async def test_media_proxy_referer_non_image_oversize_and_404(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()

    upstream_server = TestServer(_make_upstream_app())
    await upstream_server.start_server()
    try:
        base = str(upstream_server.make_url("/")).rstrip("/")
        stub = StubMediaBridge()
        stub.register("tok_cover", f"{base}/cover.jpg", {"Referer": "https://www.bilibili.com/"})
        stub.register("tok_bad_ref", f"{base}/cover.jpg", {})
        stub.register("tok_text", f"{base}/not-image.txt", {})
        stub.register("tok_huge", f"{base}/huge.png", {})

        prefix = "/app/com-xychr-ghostdownloader"
        app = create_app(
            bridge=stub,
            flowHub=FlowHub(progressInterval=0.0),
            nasFs=NasFilesystem([downloads]),
            gatewayPrefix=prefix,
            devAuth=False,
            startEngine=False,
        )
        app[APP_MAX_MEDIA_BYTES] = 1024  # 1 KB cap for fast oversize test

        async with TestClient(TestServer(app)) as client:
            auth = {"X-Trim-Userid": "1000"}

            # Unauthenticated rejected
            resp = await client.get(f"{prefix}/api/media/tok_cover")
            assert resp.status == 401

            # Valid token with Referer injection succeeds
            resp = await client.get(f"{prefix}/api/media/tok_cover", headers=auth)
            assert resp.status == 200
            assert resp.headers["Content-Type"].startswith("image/jpeg")
            assert "max-age=300" in resp.headers.get("Cache-Control", "")
            assert await resp.read() == b"\xff\xd8\xff\xe0FAKEJPEG"

            # Upstream 403 -> 502
            resp = await client.get(f"{prefix}/api/media/tok_bad_ref", headers=auth)
            assert resp.status == 502

            # Unknown token -> 404
            resp = await client.get(f"{prefix}/api/media/does_not_exist", headers=auth)
            assert resp.status == 404

            # Non-image Content-Type -> 415
            resp = await client.get(f"{prefix}/api/media/tok_text", headers=auth)
            assert resp.status == 415

            # Oversize image -> 413
            resp = await client.get(f"{prefix}/api/media/tok_huge", headers=auth)
            assert resp.status == 413
    finally:
        await upstream_server.close()


@pytest.mark.asyncio
async def test_bridge_register_media_is_blocked_from_rpc_and_dedupes() -> None:
    import asyncio
    from server.bridge import Bridge

    hub = FlowHub(progressInterval=0.0)
    bridge = Bridge(hub, loop=asyncio.get_running_loop())
    bridge.start()
    try:
        # registerMedia / resolveMedia must NEVER be callable via public RPC (anti-SSRF)
        with pytest.raises(BridgeError) as exc:
            await bridge.call("registerMedia", "http://127.0.0.1/secret", {})
        assert exc.value.status == 404

        # Deduplication returns same token for identical (url, headers)
        p1 = bridge.registerMedia("//i0.hdslb.com/bfs/archive/a.jpg", {"Referer": "https://www.bilibili.com/"})
        p2 = bridge.registerMedia("https://i0.hdslb.com/bfs/archive/a.jpg", {"Referer": "https://www.bilibili.com/"})
        assert p1.startswith("./api/media/")
        assert p1 == p2

        token = p1.rsplit("/", 1)[-1]
        resolved = bridge.resolveMedia(token)
        assert resolved == ("https://i0.hdslb.com/bfs/archive/a.jpg", {"Referer": "https://www.bilibili.com/"})
    finally:
        await bridge.astop()
