"""Integration tests for aiohttp HTTP/WS Bridge, gateway prefix, auth, and real Bridge smoke."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestClient, TestServer

from server.bridge import Bridge, BridgeError
from server.flow_hub import FlowHub
from server.main import create_app
from server.nas_fs import NasFilesystem


class FakeBridge:
    version = "4.5.1-test"
    isReady = True

    def __init__(self, hub: FlowHub) -> None:
        self._hub = hub
        self._hub.setState("tasks", [{"id": "t1", "name": "demo.zip"}])

    async def call(self, name: str, *args: Any) -> Any:
        if name.startswith("_") or name == "start":
            raise BridgeError("METHOD_NOT_FOUND", f"Unknown bridge method: {name}", status=404)
        if name == "echo":
            return {"args": list(args)}
        if name == "triggerNotice":
            self._hub.sendEvent("notice", {"kind": "taskCompleted", "taskId": "t1"})
            return None
        raise BridgeError("METHOD_NOT_FOUND", f"Unknown bridge method: {name}", status=404)

    def stop(self) -> None:
        pass


@pytest.mark.asyncio
async def test_http_ws_gateway_prefix_and_auth(tmp_path: Path) -> None:
    downloads = tmp_path / "downloads"
    downloads.mkdir()
    sample = downloads / "movie.bin"
    sample.write_bytes(b"0123456789abcdef")

    static_dir = tmp_path / "www"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html><body>GD fnOS</body></html>", encoding="utf-8")

    hub = FlowHub(progressInterval=0.0)
    fake_bridge = FakeBridge(hub)
    prefix = "/app/com-xychr-ghostdownloader"
    app = create_app(
        bridge=fake_bridge,
        flowHub=hub,
        nasFs=NasFilesystem([downloads]),
        staticDir=static_dir,
        gatewayPrefix=prefix,
        devAuth=False,
        startEngine=False,
    )

    async with TestClient(TestServer(app)) as client:
        # 1. Health endpoint open without auth, both with and without prefix
        resp = await client.get(f"{prefix}/api/health")
        assert resp.status == 200
        body = await resp.json()
        assert body["ok"] is True
        assert body["data"]["gatewayPrefix"] == prefix

        # 2. Auth required on /api/bridge/* when devAuth=False
        resp = await client.post(f"{prefix}/api/bridge/echo", json={"args": [1, 2]})
        assert resp.status == 401

        auth = {"X-Trim-Userid": "1000", "X-Trim-Isadmin": "1"}

        # 3. Authenticated HTTP Bridge RPC
        resp = await client.post(f"{prefix}/api/bridge/echo", json={"args": ["a", 42]}, headers=auth)
        assert resp.status == 200
        assert (await resp.json()) == {"ok": True, "data": {"args": ["a", 42]}}

        # 4. Private method rejected with 404
        resp = await client.post(f"{prefix}/api/bridge/_secret", json={"args": []}, headers=auth)
        assert resp.status == 404

        # 5. Static index.html has no-cache and no X-Frame-Options: DENY
        resp = await client.get(f"{prefix}/")
        assert resp.status == 200
        assert "no-store" in resp.headers.get("Cache-Control", "")
        assert resp.headers.get("X-Frame-Options") != "DENY"

        # 6. Streaming Range download & traversal protection
        resp = await client.get(
            f"{prefix}/api/fs/download",
            params={"path": str(sample)},
            headers={**auth, "Range": "bytes=0-4"},
        )
        assert resp.status == 206
        assert await resp.read() == b"01234"
        assert resp.headers["Content-Range"] == "bytes 0-4/16"

        resp = await client.get(
            f"{prefix}/api/fs/download",
            params={"path": str(tmp_path / "outside.txt")},
            headers=auth,
        )
        assert resp.status == 403

        # 7. WebSocket /bridge: replay, ping/pong, live event, WS RPC
        async with client.ws_connect(f"{prefix}/bridge", headers=auth) as ws:
            first = await ws.receive_json()
            assert first == {"type": "state", "key": "tasks", "data": [{"id": "t1", "name": "demo.zip"}]}

            await ws.send_json({"type": "ping", "ts": 12345})
            pong = await ws.receive_json()
            assert pong == {"type": "pong", "ts": 12345}

            await ws.send_json({"type": "req", "id": "r1", "name": "echo", "args": ["ws"]})
            res = await ws.receive_json()
            assert res == {"type": "res", "id": "r1", "ok": True, "data": {"args": ["ws"]}}

            await client.post(f"{prefix}/api/bridge/triggerNotice", json={"args": []}, headers=auth)
            ev = await ws.receive_json()
            assert ev["type"] == "event"
            assert ev["key"] == "notice"
            assert ev["data"]["kind"] == "taskCompleted"


@pytest.mark.asyncio
async def test_real_bridge_startup_and_queries() -> None:
    hub = FlowHub(progressInterval=0.0)
    loop = asyncio.get_running_loop()
    bridge = Bridge(hub, loop=loop)
    bridge.start()
    try:
        assert bridge.isReady is True
        settings = await bridge.call("settings")
        assert isinstance(settings, dict)
        assert settings["isLoopbackOnly"] is False

        ranges = await bridge.call("settingRanges")
        assert "maxTaskNum" in ranges

        packs = await bridge.call("packInfos")
        assert isinstance(packs, list)
        assert len(packs) >= 1

        tasks = await bridge.call("tasks")
        assert isinstance(tasks, list)

        # FlowHub should have cached initial states from _setupFlows()
        assert hub.getState("settings") is not None
        assert hub.getState("tasks") is not None
        assert hub.getState("categoryState") is not None
    finally:
        await bridge.astop()


@pytest.mark.asyncio
async def test_v470_bridge_synced_capabilities() -> None:
    from app.config.cfg import ProxyValidator, cfg

    # ProxyValidator now accepts localhost and >6-char TLDs
    pv = ProxyValidator()
    assert pv.validate("http://localhost:7890") is True
    assert pv.validate("socks5://proxy.example.network:1080") is True

    hub = FlowHub(progressInterval=0.0)
    bridge = Bridge(hub, loop=asyncio.get_running_loop())
    bridge.start()
    try:
        # New v4.7.0 config items
        settings = await bridge.call("settings")
        assert "recentFolders" in settings
        assert "shouldUseLastFolder" in settings
        assert "lastOutputFolder" in settings

        # matchUrls filters valid downloadable URLs
        matched = await bridge.call("matchUrls", "https://example.com/a.zip\nnot a url\n")
        assert isinstance(matched, list)
        assert "https://example.com/a.zip" in matched

        # packInfos includes capturedLinks
        packs = await bridge.call("packInfos")
        assert all("capturedLinks" in p for p in packs)

        # runtimes includes name & hasUpdate
        runtimes = await bridge.call("runtimes")
        assert all("name" in r and "hasUpdate" in r for r in runtimes)

        # confirmDraft returns remaining list (empty when nothing queued)
        remaining = await bridge.call("confirmDraft", True)
        assert remaining == []

        # removeHeadersPreset never deletes the last remaining preset
        initial_presets = list(cfg.headersPresets.value)
        if len(initial_presets) == 1:
            await bridge.call("removeHeadersPreset", 0)
            assert len(cfg.headersPresets.value) == 1

        # pauseTasks & cancelTaskEdit & removeRecentFolder callable cleanly
        await bridge.call("pauseTasks", [])
        await bridge.call("cancelTaskEdit", "nonexistent")
        await bridge.call("removeRecentFolder", "/tmp/nonexistent")
    finally:
        await bridge.astop()
