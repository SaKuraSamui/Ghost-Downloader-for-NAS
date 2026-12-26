"""Tests for scripts/test_download_server.py."""
from __future__ import annotations

import hashlib
import io
import zipfile

import pytest
from aiohttp.test_utils import TestClient, TestServer

from scripts.test_download_server import create_app


@pytest.mark.asyncio
async def test_index_and_api_urls() -> None:
    app = create_app()
    async with TestClient(TestServer(app)) as client:
        resp = await client.get("/api/urls")
        assert resp.status == 200
        payload = await resp.json()
        assert payload["ok"] is True
        by_name = {item["name"]: item for item in payload["data"]}

        expected_names = {
            "test-5mb.bin",
            "slow-20mb.bin",
            "slow-100mb.bin",
            "demo-package.zip",
            "redirect-demo.bin",
            "error-500.bin",
        }
        assert expected_names <= by_name.keys()
        assert by_name["test-5mb.bin"]["size"] == 5 * 1024 * 1024
        assert len(by_name["test-5mb.bin"]["sha256"]) == 64

        html_resp = await client.get("/")
        assert html_resp.status == 200
        html_text = await html_resp.text()
        assert "test-5mb.bin" in html_text
        assert by_name["test-5mb.bin"]["sha256"] in html_text


@pytest.mark.asyncio
async def test_head_range_206_and_sha256_consistency() -> None:
    app = create_app()
    async with TestClient(TestServer(app)) as client:
        urls_payload = await (await client.get("/api/urls")).json()
        by_name = {item["name"]: item for item in urls_payload["data"]}
        expected_sha = by_name["test-5mb.bin"]["sha256"]
        total_size = by_name["test-5mb.bin"]["size"]

        # HEAD check
        head = await client.head("/files/test-5mb.bin")
        assert head.status == 200
        assert head.headers["Accept-Ranges"] == "bytes"
        assert int(head.headers["Content-Length"]) == total_size
        assert "attachment" in head.headers["Content-Disposition"]
        assert head.headers["ETag"] == by_name["test-5mb.bin"]["etag"]

        # Full download SHA-256 check
        full_resp = await client.get("/files/test-5mb.bin")
        assert full_resp.status == 200
        full_bytes = await full_resp.read()
        assert len(full_bytes) == total_size
        assert hashlib.sha256(full_bytes).hexdigest() == expected_sha

        # Multi-part Range 206 consistency check (including tile boundary crossing)
        p1 = await client.get("/files/test-5mb.bin", headers={"Range": "bytes=0-100000"})
        p2 = await client.get("/files/test-5mb.bin", headers={"Range": f"bytes=100001-{total_size - 1}"})
        assert p1.status == 206
        assert p2.status == 206
        assert p1.headers["Content-Range"] == f"bytes 0-100000/{total_size}"
        assert p2.headers["Content-Range"] == f"bytes 100001-{total_size - 1}/{total_size}"
        combined = (await p1.read()) + (await p2.read())
        assert combined == full_bytes

        # Invalid range -> 416
        bad = await client.get("/files/test-5mb.bin", headers={"Range": f"bytes={total_size + 10}-"})
        assert bad.status == 416


@pytest.mark.asyncio
async def test_demo_zip_valid_and_sha256() -> None:
    app = create_app()
    async with TestClient(TestServer(app)) as client:
        urls_payload = await (await client.get("/api/urls")).json()
        by_name = {item["name"]: item for item in urls_payload["data"]}

        resp = await client.get("/files/demo-package.zip")
        assert resp.status == 200
        raw = await resp.read()
        assert hashlib.sha256(raw).hexdigest() == by_name["demo-package.zip"]["sha256"]

        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            assert zf.testzip() is None
            assert "demo-package/README.txt" in zf.namelist()
            assert "demo-package/payload.bin" in zf.namelist()


@pytest.mark.asyncio
async def test_redirect_error_and_rate_override() -> None:
    app = create_app()
    async with TestClient(TestServer(app)) as client:
        # 302 Redirect
        redir = await client.get("/files/redirect-demo.bin", allow_redirects=False)
        assert redir.status == 302
        assert redir.headers["Location"] == "/files/test-5mb.bin"

        # 500 Error
        err = await client.get("/files/error-500.bin")
        assert err.status == 500

        # Rate override (?rate=0 disables throttling for fast Range read on slow-20mb.bin)
        slow_range = await client.get(
            "/files/slow-20mb.bin?rate=0",
            headers={"Range": "bytes=0-1023"},
        )
        assert slow_range.status == 206
        assert len(await slow_range.read()) == 1024
