#!/usr/bin/env python3
"""Local deterministic HTTP test download server for Ghost Downloader fnOS.

Default listen address: http://127.0.0.1:18081
Supports HEAD, Accept-Ranges: bytes, 206 Partial Content, ETag, Content-Disposition,
per-connection rate limiting (?rate=<KB/s>), valid ZIP archive, 302 redirect, and 500 error.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import html
import io
import re
import time
import zipfile
from dataclasses import dataclass
from typing import Iterator

from aiohttp import web

CHUNK_SIZE = 64 * 1024
TILE_SIZE = 64 * 1024
RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _build_tile(seed: str, size: int = TILE_SIZE) -> bytes:
    """Build a deterministic 64 KB tile from a seed string."""
    out = bytearray()
    counter = 0
    while len(out) < size:
        out.extend(hashlib.sha256(f"{seed}:{counter}".encode("utf-8")).digest())
        counter += 1
    return bytes(out[:size])


def _iter_tile_slice(tile: bytes, start: int, length: int, chunk_size: int = CHUNK_SIZE) -> Iterator[bytes]:
    """Yield deterministic bytes for [start, start + length) without allocating the full file."""
    tile_len = len(tile)
    pos = start
    remaining = length
    while remaining > 0:
        take = min(chunk_size, remaining)
        offset = pos % tile_len
        if offset + take <= tile_len:
            yield tile[offset : offset + take]
        else:
            part1 = tile[offset:]
            need = take - len(part1)
            buf = bytearray(part1)
            while need > 0:
                step = min(tile_len, need)
                buf.extend(tile[:step])
                need -= step
            yield bytes(buf)
        pos += take
        remaining -= take


def _compute_tile_sha256(tile: bytes, total_size: int) -> str:
    h = hashlib.sha256()
    for chunk in _iter_tile_slice(tile, 0, total_size):
        h.update(chunk)
    return h.hexdigest()


def _build_demo_zip() -> bytes:
    """Build a deterministic ~2 MB valid ZIP archive in memory."""
    buf = io.BytesIO()
    fixed_time = (2025, 1, 1, 0, 0, 0)
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_STORED) as zf:
        readme = zipfile.ZipInfo("demo-package/README.txt", date_time=fixed_time)
        zf.writestr(
            readme,
            (
                "Ghost Downloader fnOS Test Package\n"
                "This is a deterministic 2 MB ZIP archive for verifying multi-thread download,\n"
                "Range resume, and SHA-256 checksum validation.\n"
            ).encode("utf-8"),
        )
        payload_info = zipfile.ZipInfo("demo-package/payload.bin", date_time=fixed_time)
        tile = _build_tile("demo-package-zip-payload")
        payload = b"".join(_iter_tile_slice(tile, 0, 2 * 1024 * 1024 - 512))
        zf.writestr(payload_info, payload)
    return buf.getvalue()


@dataclass(frozen=True)
class VirtualFile:
    name: str
    path: str
    size: int
    content_type: str
    default_rate_kb: int
    description: str
    sha256: str
    etag: str
    tile: bytes | None = None
    raw_bytes: bytes | None = None

    def iter_range(self, start: int, length: int) -> Iterator[bytes]:
        if self.raw_bytes is not None:
            pos = start
            end = start + length
            while pos < end:
                nxt = min(pos + CHUNK_SIZE, end)
                yield self.raw_bytes[pos:nxt]
                pos = nxt
        elif self.tile is not None:
            yield from _iter_tile_slice(self.tile, start, length)


def build_catalog() -> dict[str, VirtualFile]:
    specs = [
        (
            "test-5mb.bin",
            5 * 1024 * 1024,
            "application/octet-stream",
            0,
            "5 MB 全速测试文件，适合快速完成与 SHA-256 校验比对",
        ),
        (
            "slow-20mb.bin",
            20 * 1024 * 1024,
            "application/octet-stream",
            512,
            "20 MB 限速文件（默认 512 KB/s，支持 ?rate=<KB/s>），适合观察波浪进度条、暂停续传与多线程加速",
        ),
        (
            "slow-100mb.bin",
            100 * 1024 * 1024,
            "application/octet-stream",
            1024,
            "100 MB 大文件限速测试（默认 1024 KB/s，支持 ?rate=<KB/s>）",
        ),
    ]

    catalog: dict[str, VirtualFile] = {}
    for name, size, ctype, rate_kb, desc in specs:
        tile = _build_tile(f"gd-fnos-{name}")
        digest = _compute_tile_sha256(tile, size)
        catalog[name] = VirtualFile(
            name=name,
            path=f"/files/{name}",
            size=size,
            content_type=ctype,
            default_rate_kb=rate_kb,
            description=desc,
            sha256=digest,
            etag=f'"{digest[:16]}"',
            tile=tile,
        )

    zip_bytes = _build_demo_zip()
    zip_sha = hashlib.sha256(zip_bytes).hexdigest()
    catalog["demo-package.zip"] = VirtualFile(
        name="demo-package.zip",
        path="/files/demo-package.zip",
        size=len(zip_bytes),
        content_type="application/zip",
        default_rate_kb=0,
        description="2 MB 合法 ZIP 压缩包，可测试 zip_pack 文件预览/选择与解压校验",
        sha256=zip_sha,
        etag=f'"{zip_sha[:16]}"',
        raw_bytes=zip_bytes,
    )
    return catalog


APP_CATALOG = web.AppKey("catalog", dict[str, VirtualFile])


def _format_size(num: int) -> str:
    if num >= 1024 * 1024:
        return f"{num / (1024 * 1024):.2f} MB"
    if num >= 1024:
        return f"{num / 1024:.1f} KB"
    return f"{num} B"


def _build_url_entries(request: web.Request) -> list[dict]:
    base = f"{request.scheme}://{request.host}"
    catalog = request.app[APP_CATALOG]
    entries = []
    for vf in catalog.values():
        entries.append({
            "name": vf.name,
            "url": f"{base}{vf.path}",
            "path": vf.path,
            "size": vf.size,
            "sizeHuman": _format_size(vf.size),
            "defaultRateKB": vf.default_rate_kb,
            "sha256": vf.sha256,
            "etag": vf.etag,
            "description": vf.description,
        })
    entries.append({
        "name": "redirect-demo.bin",
        "url": f"{base}/files/redirect-demo.bin",
        "path": "/files/redirect-demo.bin",
        "size": catalog["test-5mb.bin"].size,
        "sizeHuman": _format_size(catalog["test-5mb.bin"].size),
        "defaultRateKB": 0,
        "sha256": catalog["test-5mb.bin"].sha256,
        "etag": catalog["test-5mb.bin"].etag,
        "description": "302 重定向到 /files/test-5mb.bin，测试重定向解析与下载",
    })
    entries.append({
        "name": "error-500.bin",
        "url": f"{base}/files/error-500.bin",
        "path": "/files/error-500.bin",
        "size": 0,
        "sizeHuman": "N/A",
        "defaultRateKB": 0,
        "sha256": "",
        "etag": "",
        "description": "始终返回 HTTP 500，用于测试任务失败提示与重试机制",
    })
    return entries


async def handle_index(request: web.Request) -> web.Response:
    entries = _build_url_entries(request)
    rows = []
    for item in entries:
        url = html.escape(item["url"])
        name = html.escape(item["name"])
        desc = html.escape(item["description"])
        sha = html.escape(item["sha256"] or "-")
        rate = f"{item['defaultRateKB']} KB/s" if item["defaultRateKB"] > 0 else "不限速"
        sha_btn = (
            f'<button class="btn-tonal" onclick="copyText(\'{sha}\', this)">复制 SHA-256</button>'
            if item["sha256"]
            else ""
        )
        rows.append(
            f"""
            <div class="card">
              <div class="card-head">
                <div>
                  <div class="title">{name}</div>
                  <div class="meta">{item["sizeHuman"]} · {rate}</div>
                </div>
                <div class="actions">
                  <button class="btn-filled" onclick="copyText('{url}', this)">复制链接</button>
                  {sha_btn}
                </div>
              </div>
              <div class="desc">{desc}</div>
              <div class="code-line"><span>URL</span><code>{url}</code></div>
              <div class="code-line"><span>SHA-256</span><code>{sha}</code></div>
            </div>
            """
        )

    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Ghost Downloader 本地测试下载源</title>
  <style>
    :root {{
      --bg: #f8f9fc; --card: #ffffff; --surface: #eef2fa;
      --primary: #415f91; --on-primary: #ffffff;
      --text: #191c20; --muted: #5c6370; --border: #dde2ec;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 28px 20px; background: var(--bg); color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .wrap {{ max-width: 920px; margin: 0 auto; }}
    h1 {{ margin: 0 0 8px; font-size: 24px; }}
    .sub {{ color: var(--muted); font-size: 14px; margin-bottom: 20px; }}
    .card {{
      background: var(--card); border: 1px solid var(--border); border-radius: 16px;
      padding: 16px 18px; margin-bottom: 12px;
    }}
    .card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
    .title {{ font-weight: 600; font-size: 16px; }}
    .meta {{ color: var(--muted); font-size: 12px; margin-top: 2px; }}
    .desc {{ color: var(--muted); font-size: 13px; margin: 10px 0; }}
    .actions {{ display: flex; gap: 8px; }}
    button {{
      border: none; border-radius: 999px; padding: 7px 14px; font-size: 13px; cursor: pointer;
      font-weight: 500;
    }}
    .btn-filled {{ background: var(--primary); color: var(--on-primary); }}
    .btn-tonal {{ background: var(--surface); color: var(--primary); }}
    .code-line {{
      display: flex; align-items: center; gap: 8px; margin-top: 6px;
      background: var(--surface); border-radius: 10px; padding: 6px 10px; font-size: 12px;
    }}
    .code-line span {{ color: var(--muted); min-width: 58px; font-weight: 600; }}
    code {{ word-break: break-all; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }}
  </style>
</head>
<body>
  <div class="wrap">
    <h1>Ghost Downloader 本地测试下载源</h1>
    <div class="sub">
      支持 HEAD / Range 206 / ETag / 动态限速（<code>?rate=KB/s</code>）/ 302 重定向 / 500 错误 · JSON 列表：<a href="/api/urls">/api/urls</a>
    </div>
    {"".join(rows)}
  </div>
  <script>
    function copyText(text, btn) {{
      const done = () => {{
        const prev = btn.textContent;
        btn.textContent = "已复制";
        setTimeout(() => btn.textContent = prev, 1200);
      }};
      if (navigator.clipboard && window.isSecureContext) {{
        navigator.clipboard.writeText(text).then(done).catch(() => fallback(text, done));
      }} else {{
        fallback(text, done);
      }}
    }}
    function fallback(text, cb) {{
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {{ document.execCommand("copy"); }} catch (e) {{}}
      document.body.removeChild(ta);
      cb();
    }}
  </script>
</body>
</html>
"""
    return web.Response(text=page, content_type="text/html", charset="utf-8")


async def handle_api_urls(request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "data": _build_url_entries(request)})


async def handle_redirect(request: web.Request) -> web.StreamResponse:
    raise web.HTTPFound(location="/files/test-5mb.bin")


async def handle_error_500(request: web.Request) -> web.Response:
    return web.Response(status=500, text="Simulated 500 Internal Server Error for download retry testing")


async def handle_file(request: web.Request) -> web.StreamResponse:
    name = request.match_info["name"]
    vf = request.app[APP_CATALOG].get(name)
    if vf is None:
        return web.Response(status=404, text=f"Unknown test file: {name}")

    start = 0
    end = vf.size - 1
    status = 200

    range_header = request.headers.get("Range")
    if range_header:
        match = RANGE_RE.match(range_header.strip())
        if not match:
            return web.Response(status=416, headers={"Content-Range": f"bytes */{vf.size}"})
        start_str, end_str = match.groups()
        if start_str and end_str:
            start, end = int(start_str), int(end_str)
        elif start_str:
            start = int(start_str)
        elif end_str:
            suffix = int(end_str)
            start = max(vf.size - suffix, 0)
        if start >= vf.size or end < start:
            return web.Response(status=416, headers={"Content-Range": f"bytes */{vf.size}"})
        end = min(end, vf.size - 1)
        status = 206

    content_length = end - start + 1
    headers = {
        "Content-Type": vf.content_type,
        "Content-Disposition": f'attachment; filename="{vf.name}"',
        "Accept-Ranges": "bytes",
        "ETag": vf.etag,
        "Content-Length": str(content_length),
        "X-Content-SHA256": vf.sha256,
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{vf.size}"

    if request.method == "HEAD":
        return web.Response(status=status, headers=headers)

    rate_kb = vf.default_rate_kb
    if "rate" in request.query:
        try:
            rate_kb = max(0, int(request.query["rate"]))
        except ValueError:
            pass
    rate_bps = rate_kb * 1024

    resp = web.StreamResponse(status=status, headers=headers)
    await resp.prepare(request)

    sent = 0
    started_at = time.monotonic()
    for chunk in vf.iter_range(start, content_length):
        await resp.write(chunk)
        sent += len(chunk)
        if rate_bps > 0:
            expected_elapsed = sent / rate_bps
            actual_elapsed = time.monotonic() - started_at
            if expected_elapsed > actual_elapsed:
                await asyncio.sleep(expected_elapsed - actual_elapsed)

    await resp.write_eof()
    return resp


def create_app() -> web.Application:
    app = web.Application()
    app[APP_CATALOG] = build_catalog()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/urls", handle_api_urls)
    app.router.add_route("GET", "/files/redirect-demo.bin", handle_redirect)
    app.router.add_route("HEAD", "/files/redirect-demo.bin", handle_redirect)
    app.router.add_route("GET", "/files/error-500.bin", handle_error_500)
    app.router.add_route("HEAD", "/files/error-500.bin", handle_error_500)
    app.router.add_route("GET", "/files/{name}", handle_file)
    app.router.add_route("HEAD", "/files/{name}", handle_file)
    return app


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ghost Downloader local test download source server")
    parser.add_argument("--host", default="127.0.0.1", help="Listen host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=18081, help="Listen port (default: 18081)")
    args = parser.parse_args(argv)

    app = create_app()
    print(f"Test download server listening on http://{args.host}:{args.port}/")
    web.run_app(app, host=args.host, port=args.port, print=None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
