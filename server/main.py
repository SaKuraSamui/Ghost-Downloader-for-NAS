"""fnOS Ghost Downloader HTTP + WebSocket server entrypoint (aiohttp + uvloop)."""
from __future__ import annotations

import argparse
import asyncio
import hmac
import html
import ipaddress
import json
import mimetypes
import os
import re
import signal
import socket
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlparse

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web
from loguru import logger

from server.bootstrap import VENDOR_ENGINE_DIR, setup_engine_paths
from server.flow_hub import FlowHub
from server.nas_fs import FsError, NasFilesystem, RootSpec, _defaultWritable
from server.platform_env import (
    DEFAULT_STREAM_TOKEN_TTL,
    PlatformEnv,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    SessionAuth,
    SlidingWindowLimiter,
    extractClientIp,
    getPlatformEnv,
    isPrivateIp,
    signStreamToken,
    verifyStreamToken,
)

setup_engine_paths()

from app.config.cfg import cfg  # noqa: E402

CHUNK_SIZE, MAX_MEDIA_BYTES = 256 * 1024, 10 * 1024 * 1024
RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_MEDIA_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
    ".flv": "video/x-flv",
    ".avi": "video/x-msvideo",
    ".ts": "video/mp2t",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
}
_VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".webm", ".mov", ".flv", ".avi", ".m4v", ".ts"})

APP_FLOW_HUB = web.AppKey("flow_hub", FlowHub)
APP_BRIDGE = web.AppKey("bridge", Any)
APP_NAS_FS = web.AppKey("nas_fs", NasFilesystem)
APP_STATIC_DIR = web.AppKey("static_dir", Path | None)
APP_GATEWAY_PREFIX = web.AppKey("gateway_prefix", str)
APP_DEV_AUTH = web.AppKey("dev_auth", bool)
APP_MAX_MEDIA_BYTES = web.AppKey("max_media_bytes", int)
APP_HTTP_CLIENT = web.AppKey("http_client", ClientSession | None)
APP_PLATFORM_ENV = web.AppKey("platform_env", PlatformEnv)
APP_SESSION_AUTH = web.AppKey("session_auth", SessionAuth)
APP_AUTH_LIMITER = web.AppKey("auth_limiter", SlidingWindowLimiter)
APP_PAIR_LIMITER = web.AppKey("pair_limiter", SlidingWindowLimiter)


def _ok(data: Any = None, status: int = 200) -> web.Response:
    return web.json_response({"ok": True, "data": data}, status=status)


def _err(code: str, message: str, *, params: dict[str, Any] | None = None, status: int = 400) -> web.Response:
    return web.json_response({"ok": False, "error": {"code": code, "message": message, "params": params or {}}}, status=status)


def _normalizePrefix(raw: str) -> str:
    return ("/" + c.lstrip("/")) if (c := raw.strip().rstrip("/")) else ""


def _stripPrefix(path: str, prefix: str) -> str:
    return (path[len(prefix):] or "/") if prefix and (path == prefix or path.startswith(prefix + "/")) else path


def _clientIp(request: web.Request) -> str:
    return extractClientIp(request.remote, request.headers.get("X-Forwarded-For"))


def _isHttpsRequest(request: web.Request) -> bool:
    proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower()
    return request.scheme == "https" or proto == "https"


def _hasValidPeerToken(request: web.Request) -> bool:
    expected = (cfg.peerLinkToken.value or "").strip()
    provided = _extractPeerToken(request)
    return bool(expected and provided and hmac.compare_digest(provided, expected))


def _hasValidStreamToken(request: web.Request) -> bool:
    st = request.query.get("st", "").strip()
    if not st:
        return False
    taskId = request.match_info.get("task_id", "").strip()
    if not taskId:
        return False
    secret = (cfg.peerLinkToken.value or "").strip()
    return verifyStreamToken(secret, taskId, st)


def _isRequestAuthenticated(request: web.Request) -> bool:
    if request.app[APP_DEV_AUTH]:
        return True
    env = request.app[APP_PLATFORM_ENV]
    if env.platform == "fnos":
        return bool(request.headers.get("X-Trim-Userid", "").strip())
    if _hasValidPeerToken(request):
        return True
    auth = request.app[APP_SESSION_AUTH]
    if not auth.enabled:
        return True
    return auth.verifyToken(request.cookies.get(SESSION_COOKIE_NAME, ""))


def _isAuthRequired(request: web.Request) -> bool:
    if request.app[APP_DEV_AUTH]:
        return False
    env = request.app[APP_PLATFORM_ENV]
    return True if env.platform == "fnos" else request.app[APP_SESSION_AUTH].enabled


@web.middleware
async def auth_middleware(request: web.Request, handler):
    rel = _stripPrefix(request.path, request.app[APP_GATEWAY_PREFIX])
    if rel in {"/api/health", "/discover", "/api/peer/pair"} or rel.startswith("/api/auth/"):
        return await handler(request)
    if rel.startswith("/api/") or rel == "/bridge":
        if _hasValidStreamToken(request):
            return await handler(request)
        env = request.app[APP_PLATFORM_ENV]
        ip = _clientIp(request)
        limiter = request.app[APP_AUTH_LIMITER]
        providedPeerTok = _extractPeerToken(request)
        if env.platform == "docker" and providedPeerTok:
            if limiter.isBlocked(ip):
                return _err("TOO_MANY_REQUESTS", "鉴权失败次数过多，请 5 分钟后再试", status=429)
            if _hasValidPeerToken(request):
                limiter.reset(ip)
                return await handler(request)
            if limiter.recordFailure(ip):
                return _err("TOO_MANY_REQUESTS", "鉴权失败次数过多，请 5 分钟后再试", status=429)
            return _err("UNAUTHORIZED", "Peer Link Token 无效", status=401)
        if not _isRequestAuthenticated(request):
            msg = "缺少 fnOS 登录态头 X-Trim-Userid" if env.platform == "fnos" else "请先登录"
            return _err("UNAUTHORIZED", msg, status=401)
    return await handler(request)


async def handle_health(request: web.Request) -> web.Response:
    b = request.app[APP_BRIDGE]
    env = request.app[APP_PLATFORM_ENV]
    return _ok({
        "status": "ok",
        "version": getattr(b, "version", "0.0.0"),
        "engineReady": bool(getattr(b, "isReady", False)),
        "gatewayPrefix": request.app[APP_GATEWAY_PREFIX],
        "platform": env.platform,
        "uiMode": env.uiMode,
        "authRequired": _isAuthRequired(request),
        "authenticated": _isRequestAuthenticated(request),
    })


async def handle_auth_status(request: web.Request) -> web.Response:
    env = request.app[APP_PLATFORM_ENV]
    authed = _isRequestAuthenticated(request)
    return _ok({
        "platform": env.platform,
        "authRequired": _isAuthRequired(request),
        "authenticated": authed,
        "username": env.username if (authed and env.platform == "docker") else "",
    })


async def handle_auth_login(request: web.Request) -> web.Response:
    auth = request.app[APP_SESSION_AUTH]
    if not auth.enabled:
        return _ok({"authenticated": True, "username": auth.username})
    ip = _clientIp(request)
    limiter = request.app[APP_AUTH_LIMITER]
    if limiter.isBlocked(ip):
        return _err("TOO_MANY_REQUESTS", "登录失败次数过多，请 5 分钟后再试", status=429)
    try:
        body = await request.json()
    except Exception:
        return _err("INVALID_JSON", "请求体必须是合法 JSON", status=400)
    if not isinstance(body, dict):
        return _err("INVALID_ARGS", "请求体必须是 JSON 对象", status=400)
    username = str(body.get("username") if body.get("username") is not None else auth.username).strip()
    password = str(body.get("password") or "")
    if not auth.verifyCredentials(username, password):
        if limiter.recordFailure(ip):
            return _err("TOO_MANY_REQUESTS", "登录失败次数过多，请 5 分钟后再试", status=429)
        return _err("INVALID_CREDENTIALS", "用户名或密码错误", status=401)
    limiter.reset(ip)
    resp = _ok({"authenticated": True, "username": auth.username})
    resp.set_cookie(
        SESSION_COOKIE_NAME,
        auth.issueToken(),
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=_isHttpsRequest(request),
        samesite="Lax",
        path="/",
    )
    return resp


async def handle_auth_logout(request: web.Request) -> web.Response:
    resp = _ok({"authenticated": False})
    resp.del_cookie(SESSION_COOKIE_NAME, path="/")
    return resp


async def handle_bridge_rpc(request: web.Request) -> web.Response:
    from server.bridge import BridgeError
    if (bridge := request.app[APP_BRIDGE]) is None:
        return _err("ENGINE_UNAVAILABLE", "Engine 未初始化", status=503)
    args: list[Any] = []
    if request.can_read_body and (raw := (await request.text()).strip()):
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            return _err("INVALID_JSON", "请求体不是合法 JSON", status=400)
        if not isinstance(body, dict) or not isinstance(body.get("args", []), list):
            return _err("INVALID_ARGS", "请求体必须是含 args 数组的 JSON 对象", status=400)
        args = body.get("args", [])
    try:
        return _ok(await bridge.call(request.match_info["name"], *args))
    except BridgeError as e:
        return _err(e.code, e.message, params=e.params, status=e.status)


async def handle_ws(request: web.Request, *, peerClientName: str | None = None) -> web.WebSocketResponse:
    from server.bridge import BridgeError
    hub, bridge = request.app[APP_FLOW_HUB], request.app[APP_BRIDGE]
    ws = web.WebSocketResponse(heartbeat=25.0, autoping=True)
    await ws.prepare(request)
    effectivePeerName = peerClientName
    if effectivePeerName is None and request.app[APP_PLATFORM_ENV].platform == "docker" and _hasValidPeerToken(request):
        effectivePeerName = request.query.get("clientName", "").strip() or "Ghost Downloader PC"
    peerId = (
        bridge.registerPeer(effectivePeerName, _clientIp(request), ws)
        if effectivePeerName is not None and bridge is not None and hasattr(bridge, "registerPeer")
        else None
    )
    await hub.register(ws, replay=True)

    async def send(obj: dict[str, Any]) -> None:
        if not ws.closed:
            await ws.send_str(json.dumps(obj, ensure_ascii=False))

    rpcTasks: set[asyncio.Task] = set()

    async def runRpc(reqId: Any, name: str, reqArgs: list[Any]) -> None:
        try:
            await send({"type": "res", "id": reqId, "ok": True, "data": await bridge.call(name, *reqArgs)})
        except BridgeError as e:
            await send({"type": "res", "id": reqId, "ok": False, "error": e.toDict()})
        except Exception as e:
            await send({"type": "res", "id": reqId, "ok": False, "error": {"code": "BRIDGE_ERROR", "message": str(e), "params": {}}})

    try:
        async for msg in ws:
            if msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE): break
            if msg.type != WSMsgType.TEXT: continue
            try: payload = json.loads(msg.data)
            except json.JSONDecodeError: continue
            if not isinstance(payload, dict): continue
            t = payload.get("type")
            if t == "ping":
                await send({"type": "pong", "ts": payload.get("ts")})
            elif t == "sub":
                keys = payload.get("keys")
                await hub.replayTo(ws, [str(k) for k in keys] if isinstance(keys, list) else None)
            elif t == "req":
                reqId, name, reqArgs = payload.get("id"), str(payload.get("name") or ""), payload.get("args") or []
                if not isinstance(reqArgs, list):
                    await send({"type": "res", "id": reqId, "ok": False, "error": {"code": "INVALID_ARGS", "message": "`args` must be a list", "params": {}}})
                elif bridge is None:
                    await send({"type": "res", "id": reqId, "ok": False, "error": {"code": "ENGINE_UNAVAILABLE", "message": "Engine not ready", "params": {}}})
                else:
                    task = asyncio.create_task(runRpc(reqId, name, reqArgs))
                    rpcTasks.add(task)
                    task.add_done_callback(rpcTasks.discard)
    finally:
        for task in list(rpcTasks):
            task.cancel()
        hub.unregister(ws)
        if peerId is not None and bridge is not None and hasattr(bridge, "unregisterPeer"):
            bridge.unregisterPeer(peerId)
    return ws


async def handle_fs_roots(request: web.Request) -> web.Response:
    return _ok(await asyncio.to_thread(request.app[APP_NAS_FS].listRoots))


async def handle_fs_list(request: web.Request) -> web.Response:
    try:
        return _ok(await asyncio.to_thread(request.app[APP_NAS_FS].listDir, request.query.get("path"), dirsOnly=request.query.get("dirsOnly", "").lower() in {"1", "true", "yes"}))
    except FsError as e:
        return _err(e.code, e.message, params=e.params, status=e.status)


async def handle_fs_mkdir(request: web.Request) -> web.Response:
    try: body = await request.json()
    except Exception: return _err("INVALID_JSON", "请求体必须是合法 JSON", status=400)
    if not isinstance(body, dict): return _err("INVALID_ARGS", "请求体必须是 JSON 对象", status=400)
    try:
        return _ok(await asyncio.to_thread(request.app[APP_NAS_FS].mkdir, str(body.get("path") or ""), None if body.get("name") is None else str(body["name"])))
    except FsError as e:
        return _err(e.code, e.message, params=e.params, status=e.status)


def _parseRange(header: str, fileSize: int) -> tuple[int, int] | None:
    if not (m := RANGE_RE.match(header.strip())): return None
    s, e = m.groups()
    start, end = (int(s), int(e)) if (s and e) else ((int(s), fileSize - 1) if s else ((max(fileSize - int(e), 0), fileSize - 1) if e else (-1, -1)))
    return (start, min(end, fileSize - 1)) if 0 <= start < fileSize and end >= start else None


def _guessMediaMime(filePath: Path) -> str:
    return _MEDIA_MIME_TYPES.get(filePath.suffix.lower()) or mimetypes.guess_type(filePath.name)[0] or "application/octet-stream"


def _formatByteSize(size: int) -> str:
    units = ("B", "KB", "MB", "GB", "TB")
    val = float(max(0, size))
    for unit in units:
        if val < 1024.0 or unit == units[-1]:
            return f"{int(val)} {unit}" if unit == "B" else f"{val:.2f} {unit}"
        val /= 1024.0
    return f"{size} B"


async def _streamLocalFile(
    request: web.Request,
    filePath: Path,
    *,
    disposition: str = "attachment",
    contentType: str | None = None,
) -> web.StreamResponse:
    try:
        fileSize = (await asyncio.to_thread(filePath.stat)).st_size
    except FileNotFoundError:
        return _err("PATH_NOT_FOUND", "文件不存在或已被移除", status=404)

    start, end, status = 0, fileSize - 1, 200
    if (rh := request.headers.get("Range")) and fileSize > 0:
        if (parsed := _parseRange(rh, fileSize)) is None:
            return web.Response(status=416, headers={"Content-Range": f"bytes */{fileSize}"})
        start, end, status = parsed[0], parsed[1], 206

    length = max(0, end - start + 1) if fileSize > 0 else 0
    headers = {
        "Content-Type": contentType or _guessMediaMime(filePath),
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(filePath.name)}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        **({"Content-Range": f"bytes {start}-{end}/{fileSize}"} if status == 206 else {}),
    }
    if request.method == "HEAD":
        return web.Response(status=status, headers=headers)

    resp = web.StreamResponse(status=status, headers=headers)
    await resp.prepare(request)
    if length > 0:
        def _openAt() -> Any:
            fh = filePath.open("rb")
            try:
                if start > 0:
                    fh.seek(start)
                return fh
            except Exception:
                fh.close()
                raise

        f = None
        try:
            f = await asyncio.to_thread(_openAt)
            rem = length
            while rem > 0 and (chunk := await asyncio.to_thread(f.read, min(CHUNK_SIZE, rem))):
                await resp.write(chunk)
                rem -= len(chunk)
        except (FileNotFoundError, ConnectionResetError, asyncio.CancelledError):
            return resp
        finally:
            if f is not None:
                f.close()
    try:
        await resp.write_eof()
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    return resp


async def handle_fs_download(request: web.Request) -> web.StreamResponse:
    try:
        filePath = await asyncio.to_thread(request.app[APP_NAS_FS].resolveDownloadFile, request.query.get("path", ""))
    except FsError as e:
        return _err(e.code, e.message, params=e.params, status=e.status)
    return await _streamLocalFile(request, filePath, disposition="attachment")


async def _isPublicRedirectTarget(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_global
    except ValueError:
        pass
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except OSError:
        return False
    return bool(infos) and all(ipaddress.ip_address(info[4][0]).is_global for info in infos)


async def _getHttpClient(app: web.Application) -> ClientSession:
    session = app[APP_HTTP_CLIENT]
    if session is None or session.closed:
        session = ClientSession(timeout=ClientTimeout(total=15))
        app[APP_HTTP_CLIENT] = session
    return session


async def handle_media_proxy(request: web.Request) -> web.StreamResponse:
    bridge, token = request.app[APP_BRIDGE], request.match_info.get("token", "").strip()
    if (entry := bridge.resolveMedia(token) if (bridge and token and hasattr(bridge, "resolveMedia")) else None) is None:
        return _err("NOT_FOUND", "媒体资源不存在或已过期", status=404)
    targetUrl, reqHeaders, maxBytes = entry[0], entry[1], request.app[APP_MAX_MEDIA_BYTES]
    try:
        from app.config.cfg import proxy as getProxy
        proxyUrl = getProxy(frozenset({"http", "https"}))
    except Exception:
        proxyUrl = None
    try:
        session = await _getHttpClient(request.app)
        currentUrl = targetUrl
        for _ in range(4):
            async with session.get(currentUrl, headers=reqHeaders, proxy=proxyUrl, allow_redirects=False) as up:
                if up.status in {301, 302, 303, 307, 308} and (loc := up.headers.get("Location")):
                    nextUrl = urljoin(currentUrl, loc)
                    if not await _isPublicRedirectTarget(nextUrl):
                        return _err("FORBIDDEN_REDIRECT", "禁止重定向至内网或非公网地址", status=403)
                    currentUrl = nextUrl
                    continue
                if up.status != 200:
                    return _err("UPSTREAM_ERROR", f"上游图片返回 HTTP {up.status}", status=502)
                ctype = (up.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if not ctype.startswith("image/"):
                    return _err("UNSUPPORTED_MEDIA_TYPE", f"上游响应不是图片类型: {ctype or 'unknown'}", status=415)
                if (cl := up.headers.get("Content-Length")) and cl.isdigit() and int(cl) > maxBytes:
                    return _err("PAYLOAD_TOO_LARGE", "图片大小超过允许上限", status=413)
                chunks, total = [], 0
                async for chunk in up.content.iter_chunked(CHUNK_SIZE):
                    if (total := total + len(chunk)) > maxBytes:
                        return _err("PAYLOAD_TOO_LARGE", "图片大小超过允许上限", status=413)
                    chunks.append(chunk)
                return web.Response(body=b"".join(chunks), status=200, headers={"Content-Type": ctype, "Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff"})
        return _err("TOO_MANY_REDIRECTS", "图片重定向次数过多", status=502)
    except asyncio.TimeoutError:
        return _err("UPSTREAM_TIMEOUT", "获取图片超时", status=504)
    except Exception as e:
        logger.warning("Media proxy fetch failed for token {}: {}", token, e)
        return _err("UPSTREAM_ERROR", f"获取图片失败: {e}", status=502)


async def handle_static(request: web.Request) -> web.StreamResponse:
    if (staticDir := request.app[APP_STATIC_DIR]) is None or not staticDir.is_dir():
        return web.Response(status=404, text="Static UI directory not configured")
    rel = request.match_info.get("tail", "").lstrip("/")
    if rel == "api" or rel.startswith("api/"):
        return _err("NOT_FOUND", "API endpoint not found", status=404)
    root = staticDir.resolve()
    cand = (root / (rel or "index.html")).resolve()
    if not cand.is_relative_to(root):
        return web.Response(status=403, text="Forbidden")
    if not cand.is_file() and not (cand := (root / "index.html").resolve()).is_file():
        return web.Response(status=404, text="index.html not found")
    resp = web.FileResponse(cand)
    if cand.name == "index.html":
        resp.headers["Cache-Control"], resp.headers["Pragma"] = "no-cache, no-store, must-revalidate", "no-cache"
    return resp


def build_default_nas_fs(platformEnv: PlatformEnv | None = None) -> NasFilesystem:
    env = platformEnv or getPlatformEnv()
    if env.platform == "docker":
        roots = list(env.downloadRoots) or [Path("/downloads")]
        specs = []
        for idx, p in enumerate(roots):
            if idx == 0:
                try:
                    p.mkdir(parents=True, exist_ok=True)
                except OSError:
                    pass
            specs.append(RootSpec(path=p, source="mount"))
        defaultRoot = next((s.path for s in specs if _defaultWritable(s.path)), specs[0].path)
        return NasFilesystem(roots=specs, defaultFolder=defaultRoot)

    from app.config.paths import DOWNLOAD_DIR, getAuthorizedRoots, getShareRoots
    shareRoots = list(getShareRoots())
    specs = []
    for p in (shareRoots or [DOWNLOAD_DIR]):
        try: p.mkdir(parents=True, exist_ok=True)
        except OSError: pass
        specs.append(RootSpec(path=p, source="share"))
    specs.extend(RootSpec(path=p, source="authorized") for p in getAuthorizedRoots())
    return NasFilesystem(roots=specs, defaultFolder=shareRoots[0] if shareRoots else DOWNLOAD_DIR)


def create_app(*, bridge: Any | None = None, flowHub: FlowHub | None = None, nasFs: NasFilesystem | None = None, staticDir: Path | None = None, gatewayPrefix: str = "", devAuth: bool = False, startEngine: bool = True, platformEnv: PlatformEnv | None = None) -> web.Application:
    app = web.Application(middlewares=[auth_middleware])
    env = platformEnv or getPlatformEnv()
    hub, prefix = flowHub or FlowHub(), _normalizePrefix(gatewayPrefix)
    app[APP_PLATFORM_ENV] = env
    app[APP_SESSION_AUTH] = SessionAuth(env.username, env.password if env.platform == "docker" else "")
    app[APP_AUTH_LIMITER] = SlidingWindowLimiter(maxAttempts=10, windowSeconds=300.0, lockSeconds=300.0)
    app[APP_PAIR_LIMITER] = SlidingWindowLimiter(maxAttempts=3, windowSeconds=60.0)
    app[APP_FLOW_HUB], app[APP_BRIDGE], app[APP_NAS_FS] = hub, bridge, nasFs or build_default_nas_fs(env)
    app[APP_STATIC_DIR] = staticDir.resolve() if staticDir else None
    app[APP_GATEWAY_PREFIX], app[APP_DEV_AUTH], app[APP_MAX_MEDIA_BYTES] = prefix, devAuth, MAX_MEDIA_BYTES
    app[APP_HTTP_CLIENT] = None

    async def _on_startup(a: web.Application) -> None:
        a[APP_HTTP_CLIENT] = ClientSession(timeout=ClientTimeout(total=15))
        if a[APP_BRIDGE] is None and startEngine:
            from server.bridge import Bridge
            b = Bridge(
                hub,
                loop=asyncio.get_running_loop(),
                nasFs=a[APP_NAS_FS],
            )
            b.start()
            a[APP_BRIDGE] = b

    async def _on_shutdown(a: web.Application) -> None:
        await hub.closeAll()
        if (httpClient := a[APP_HTTP_CLIENT]) is not None and not httpClient.closed:
            await httpClient.close()
        if (b := a[APP_BRIDGE]) is not None:
            await b.astop() if hasattr(b, "astop") else (b.stop() if hasattr(b, "stop") else None)

    app.on_startup.append(_on_startup)
    app.on_shutdown.append(_on_shutdown)

    for p in ([""] if not prefix else ["", prefix]):
        for method, route, handler in (
            ("GET", f"{p}/api/health", handle_health),
            ("GET", f"{p}/api/auth/status", handle_auth_status),
            ("POST", f"{p}/api/auth/login", handle_auth_login),
            ("POST", f"{p}/api/auth/logout", handle_auth_logout),
            ("POST", f"{p}/api/bridge/{{name}}", handle_bridge_rpc),
            ("GET", f"{p}/bridge", handle_ws), ("GET", f"{p}/api/fs/roots", handle_fs_roots),
            ("GET", f"{p}/api/fs/list", handle_fs_list), ("POST", f"{p}/api/fs/mkdir", handle_fs_mkdir),
            ("GET", f"{p}/api/fs/download", handle_fs_download), ("GET", f"{p}/api/media/{{token}}", handle_media_proxy),
            ("GET", f"{p}/api/tasks/{{task_id}}/stream", handle_task_stream),
            ("HEAD", f"{p}/api/tasks/{{task_id}}/stream", handle_task_stream),
            *(
                (
                    ("GET", f"{p}/discover", handle_peer_discover),
                    ("OPTIONS", f"{p}/discover", handle_peer_discover),
                    ("POST", f"{p}/api/peer/pair", handle_peer_pair),
                    ("GET", f"{p}/api/tasks/{{task_id}}/player", handle_task_player),
                )
                if env.platform == "docker"
                else ()
            ),
        ):
            app.router.add_route(method, route, handler)
    for route in (*( (prefix, f"{prefix}/", f"{prefix}/{{tail:.*}}") if prefix else () ), "/", "/{tail:.*}"):
        app.router.add_get(route, handle_static)
    return app


def _extractPeerToken(request: web.Request) -> str:
    auth = request.headers.get("Authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.query.get("token", "").strip()


@web.middleware
async def peer_auth_middleware(request: web.Request, handler):
    if request.path in {"/discover", "/api/peer/pair"}:
        return await handler(request)
    if _hasValidStreamToken(request):
        return await handler(request)
    ip = _clientIp(request)
    limiter = request.app[APP_AUTH_LIMITER]
    if limiter.isBlocked(ip):
        return _err("TOO_MANY_REQUESTS", "鉴权失败次数过多，请 5 分钟后再试", status=429)
    if not _hasValidPeerToken(request):
        if limiter.recordFailure(ip):
            return _err("TOO_MANY_REQUESTS", "鉴权失败次数过多，请 5 分钟后再试", status=429)
        return _err("UNAUTHORIZED", "Peer Link Token 无效或缺失", status=401)
    limiter.reset(ip)
    return await handler(request)


async def handle_peer_discover(request: web.Request) -> web.Response:
    from app.config.cfg import cfg
    if not cfg.isDiscoverEnabled.value:
        return _err("DISCOVER_DISABLED", "局域网发现已禁用", status=404)
    bridge = request.app[APP_BRIDGE]
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, OPTIONS",
        "Access-Control-Allow-Headers": "*",
    }
    if request.method == "OPTIONS":
        return web.Response(status=200, headers=headers)
    env = request.app[APP_PLATFORM_ENV]
    return web.json_response({
        "service": "ghost-downloader-fnos",
        "platform": env.platform,
        "serverId": str(cfg.serverId.value or ""),
        "protocolVersion": 1,
        "hostname": socket.gethostname(),
        "version": getattr(bridge, "version", "0.0.0"),
        "port": int(cfg.peerLinkPort.value),
        "pairRequired": True,
    }, headers=headers)


async def handle_peer_pair(request: web.Request) -> web.Response:
    from app.config.cfg import cfg
    bridge = request.app[APP_BRIDGE]
    if bridge is None or not hasattr(bridge, "requestPeerPair"):
        return _err("ENGINE_UNAVAILABLE", "Engine 未初始化", status=503)
    ip = _clientIp(request)
    if not cfg.allowRemotePairing.value and not isPrivateIp(ip):
        return _err("REMOTE_PAIR_DISABLED", "已禁用非局域网远程配对，请手动复制 Token", status=403)
    if not request.app[APP_PAIR_LIMITER].allow(ip):
        return _err("TOO_MANY_REQUESTS", "配对请求过于频繁，请稍后再试", status=429)
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        return _err("INVALID_ARGS", "请求体必须是 JSON 对象", status=400)
    clientName = str(body.get("clientName") or "Ghost Downloader PC")
    version = str(body.get("version") or "")
    res = await bridge.requestPeerPair(clientName, version, ip)
    return web.json_response(res)


async def handle_peer_ws(request: web.Request) -> web.WebSocketResponse:
    clientName = request.query.get("clientName", "").strip() or "Ghost Downloader PC"
    return await handle_ws(request, peerClientName=clientName)


def _pickTaskMediaPath(task: Any) -> Path | None:
    raw = getattr(task, "outputPath", None)
    if not raw:
        return None
    candidate = Path(raw)
    if candidate.is_file():
        return candidate
    if candidate.is_dir():
        files = getattr(task, "files", None) or []
        for f in files:
            rel = getattr(f, "relativePath", "") or ""
            if not rel:
                continue
            p = candidate / rel
            if p.is_file() and p.suffix.lower() in _VIDEO_EXTENSIONS:
                return p
        for p in sorted(candidate.rglob("*")):
            if p.is_file() and p.suffix.lower() in _VIDEO_EXTENSIONS:
                return p
    return candidate


async def _resolveCompletedTaskFile(request: web.Request) -> tuple[Any, Path] | web.Response:
    from app.models.task import TaskStatus

    bridge = request.app[APP_BRIDGE]
    taskService = getattr(bridge, "_taskService", None) if bridge is not None else None
    if taskService is None:
        return _err("ENGINE_UNAVAILABLE", "Engine 未初始化", status=503)
    taskId = request.match_info.get("task_id", "").strip()
    task = taskService.taskById(taskId)
    if task is None:
        return _err("TASK_NOT_FOUND", "任务不存在", status=404)
    if getattr(task, "status", None) != TaskStatus.COMPLETED:
        return _err("TASK_NOT_COMPLETED", "任务尚未完成，暂不支持播放", status=409)
    candidate = await asyncio.to_thread(_pickTaskMediaPath, task)
    if candidate is None:
        return _err("PATH_NOT_FOUND", "任务没有可播放的输出文件", status=404)
    try:
        resolved = await asyncio.to_thread(request.app[APP_NAS_FS].resolveDownloadFile, str(candidate))
    except FsError as e:
        return _err(e.code, e.message, params=e.params, status=e.status)
    return task, resolved


async def handle_task_stream(request: web.Request) -> web.StreamResponse:
    res = await _resolveCompletedTaskFile(request)
    if isinstance(res, web.Response):
        return res
    _, filePath = res
    return await _streamLocalFile(request, filePath, disposition="inline")


def _renderPlayerHtml(title: str, streamRelUrl: str, sizeText: str, mimeType: str, *, platform: str = "fnos") -> str:
    safeTitle = html.escape(title)
    safeUrl = html.escape(streamRelUrl, quote=True)
    safeSize = html.escape(sizeText)
    safeMime = html.escape(mimeType)
    sourceLabel = "Docker NAS (Ghost Downloader)" if platform == "docker" else "飞牛 NAS (Ghost Downloader)"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{safeTitle} - Ghost Downloader NAS</title>
<style>
  :root {{ color-scheme: dark; --bg: #0b0d12; --card: #141822; --border: rgba(255,255,255,.1); --text: #eef1f7; --muted: #9aa4b6; --accent: #4c8dff; --accent-hover: #6ba1ff; }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; min-height: 100vh; background: radial-gradient(circle at top, #171d2c 0%, var(--bg) 55%); color: var(--text); font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Microsoft YaHei", sans-serif; display: flex; flex-direction: column; align-items: center; padding: 20px 16px 32px; }}
  .wrap {{ width: 100%; max-width: 1120px; display: flex; flex-direction: column; gap: 14px; }}
  .header {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 14px 18px; }}
  .title-box {{ min-width: 0; flex: 1 1 320px; }}
  .title {{ margin: 0; font-size: 16px; font-weight: 600; word-break: break-all; }}
  .meta {{ margin-top: 4px; color: var(--muted); font-size: 12px; display: flex; gap: 12px; flex-wrap: wrap; }}
  .actions {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .btn {{ appearance: none; border: 1px solid var(--border); background: rgba(255,255,255,.06); color: var(--text); border-radius: 9px; padding: 8px 14px; font-size: 13px; cursor: pointer; text-decoration: none; transition: background .15s, border-color .15s; }}
  .btn:hover {{ background: rgba(255,255,255,.12); }}
  .btn.primary {{ background: var(--accent); border-color: transparent; color: #fff; font-weight: 500; }}
  .btn.primary:hover {{ background: var(--accent-hover); }}
  .stage {{ background: #000; border-radius: 14px; overflow: hidden; border: 1px solid var(--border); box-shadow: 0 20px 50px rgba(0,0,0,.45); }}
  video {{ display: block; width: 100%; max-height: 76vh; background: #000; outline: none; }}
  .tip {{ color: var(--muted); font-size: 12px; text-align: center; }}
  #toast {{ position: fixed; bottom: 24px; left: 50%; transform: translateX(-50%); background: rgba(20,24,34,.95); border: 1px solid var(--border); color: var(--text); padding: 8px 16px; border-radius: 999px; font-size: 13px; opacity: 0; pointer-events: none; transition: opacity .2s; }}
  #toast.show {{ opacity: 1; }}
</style>
</head>
<body>
  <div class="wrap">
    <div class="header">
      <div class="title-box">
        <h1 class="title">{safeTitle}</h1>
        <div class="meta"><span>大小：{safeSize}</span><span>格式：{safeMime}</span><span>来源：{sourceLabel}</span></div>
      </div>
      <div class="actions">
        <button class="btn primary" id="copyBtn" type="button">复制直链 (VLC / PotPlayer)</button>
        <a class="btn" href="{safeUrl}" download="{safeTitle}">下载原文件</a>
      </div>
    </div>
    <div class="stage">
      <video id="player" controls autoplay playsinline preload="metadata" src="{safeUrl}"></video>
    </div>
    <div class="tip">支持进度条任意拖动跳转；若浏览器无法解码 MKV / HEVC 等封装编码，可点击上方按钮复制直链到 VLC、PotPlayer 或 IINA 播放。</div>
  </div>
  <div id="toast"></div>
<script>
(function() {{
  var relUrl = {json.dumps(streamRelUrl)};
  var absUrl = new URL(relUrl, window.location.href).href;
  var toast = document.getElementById("toast");
  var timer = null;
  function showToast(msg) {{
    toast.textContent = msg;
    toast.classList.add("show");
    clearTimeout(timer);
    timer = setTimeout(function() {{ toast.classList.remove("show"); }}, 2200);
  }}
  document.getElementById("copyBtn").addEventListener("click", function() {{
    if (navigator.clipboard && window.isSecureContext) {{
      navigator.clipboard.writeText(absUrl).then(function() {{ showToast("已复制流媒体直链"); }}).catch(fallbackCopy);
    }} else {{
      fallbackCopy();
    }}
  }});
  function fallbackCopy() {{
    var ta = document.createElement("textarea");
    ta.value = absUrl;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {{ document.execCommand("copy"); showToast("已复制流媒体直链"); }}
    catch (e) {{ showToast("复制失败，请手动复制地址"); }}
    document.body.removeChild(ta);
  }}
}})();
</script>
</body>
</html>
"""


async def handle_task_player(request: web.Request) -> web.Response:
    from app.config.cfg import cfg
    res = await _resolveCompletedTaskFile(request)
    if isinstance(res, web.Response):
        return res
    _, filePath = res
    try:
        fileSize = (await asyncio.to_thread(filePath.stat)).st_size
    except FileNotFoundError:
        return _err("PATH_NOT_FOUND", "文件不存在或已被移除", status=404)
    taskId = request.match_info.get("task_id", "").strip()
    secret = (cfg.peerLinkToken.value or "").strip()
    if secret and taskId:
        st = signStreamToken(secret, taskId, ttl=DEFAULT_STREAM_TOKEN_TTL)
        streamRelUrl = f"./stream?st={quote(st, safe='')}"
    else:
        token = _extractPeerToken(request)
        streamRelUrl = f"./stream?token={quote(token, safe='')}" if token else "./stream"
    platform = request.app[APP_PLATFORM_ENV].platform
    body = _renderPlayerHtml(filePath.name, streamRelUrl, _formatByteSize(fileSize), _guessMediaMime(filePath), platform=platform)
    return web.Response(
        text=body,
        status=200,
        content_type="text/html",
        charset="utf-8",
        headers={"Cache-Control": "no-store"},
    )


def create_peer_app(
    *,
    bridge: Any,
    flowHub: FlowHub,
    nasFs: NasFilesystem,
    httpClient: ClientSession | None = None,
    platformEnv: PlatformEnv | None = None,
) -> web.Application:
    app = web.Application(middlewares=[peer_auth_middleware])
    app[APP_PLATFORM_ENV] = platformEnv or getPlatformEnv()
    app[APP_AUTH_LIMITER] = SlidingWindowLimiter(maxAttempts=10, windowSeconds=300.0, lockSeconds=300.0)
    app[APP_PAIR_LIMITER] = SlidingWindowLimiter(maxAttempts=3, windowSeconds=60.0)
    app[APP_FLOW_HUB], app[APP_BRIDGE], app[APP_NAS_FS] = flowHub, bridge, nasFs
    app[APP_STATIC_DIR], app[APP_GATEWAY_PREFIX], app[APP_DEV_AUTH] = None, "", True
    app[APP_MAX_MEDIA_BYTES], app[APP_HTTP_CLIENT] = MAX_MEDIA_BYTES, httpClient

    async def _on_startup(a: web.Application) -> None:
        if a[APP_HTTP_CLIENT] is None:
            a[APP_HTTP_CLIENT] = ClientSession(timeout=ClientTimeout(total=15))

    async def _on_shutdown(a: web.Application) -> None:
        if httpClient is None and a[APP_HTTP_CLIENT] is not None and not a[APP_HTTP_CLIENT].closed:
            await a[APP_HTTP_CLIENT].close()

    app.on_startup.append(_on_startup)
    app.on_shutdown.append(_on_shutdown)

    for method, route, handler in (
        ("GET", "/discover", handle_peer_discover),
        ("OPTIONS", "/discover", handle_peer_discover),
        ("POST", "/api/peer/pair", handle_peer_pair),
        ("GET", "/bridge", handle_peer_ws),
        ("POST", "/api/bridge/{name}", handle_bridge_rpc),
        ("GET", "/api/fs/roots", handle_fs_roots),
        ("GET", "/api/fs/list", handle_fs_list),
        ("GET", "/api/media/{token}", handle_media_proxy),
        ("GET", "/api/tasks/{task_id}/stream", handle_task_stream),
        ("HEAD", "/api/tasks/{task_id}/stream", handle_task_stream),
        ("GET", "/api/tasks/{task_id}/player", handle_task_player),
    ):
        app.router.add_route(method, route, handler)
    return app


class _PeerLinkManager:
    def __init__(self, mainApp: web.Application) -> None:
        self._mainApp = mainApp
        self._runner: web.AppRunner | None = None
        self._bound: tuple[str, int] | None = None
        self._lock = asyncio.Lock()

    async def sync(self) -> None:
        from app.config.cfg import cfg
        async with self._lock:
            enabled = bool(cfg.isPeerLinkEnabled.value)
            host = "127.0.0.1" if cfg.isLoopbackOnly.value else "0.0.0.0"
            port = int(cfg.peerLinkPort.value)
            if enabled and self._runner is not None and self._bound == (host, port):
                return
            await self._stopLocked()
            if not enabled:
                return
            peerApp = create_peer_app(
                bridge=self._mainApp[APP_BRIDGE],
                flowHub=self._mainApp[APP_FLOW_HUB],
                nasFs=self._mainApp[APP_NAS_FS],
                httpClient=self._mainApp[APP_HTTP_CLIENT],
                platformEnv=self._mainApp[APP_PLATFORM_ENV],
            )
            runner = web.AppRunner(peerApp, access_log=None)
            await runner.setup()
            try:
                await web.TCPSite(runner, host, port).start()
                self._runner, self._bound = runner, (host, port)
                logger.info("Peer Link listening on http://{}:{}", host, port)
            except OSError as e:
                await runner.cleanup()
                logger.error("Peer Link failed to bind {}:{}: {}", host, port, e)

    async def _stopLocked(self) -> None:
        if self._runner is not None:
            runner, self._runner, self._bound = self._runner, None, None
            await runner.cleanup()

    async def stop(self) -> None:
        async with self._lock:
            await self._stopLocked()


async def _serve(args: argparse.Namespace) -> None:
    app = create_app(staticDir=Path(args.static_dir) if args.static_dir else None, gatewayPrefix=args.gateway_prefix, devAuth=args.dev_auth, startEngine=not args.no_engine)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    sockPath = Path(args.unix_socket) if args.unix_socket else None
    peerMgr = _PeerLinkManager(app) if not args.no_engine else None
    try:
        if sockPath is not None:
            sockPath.parent.mkdir(parents=True, exist_ok=True); sockPath.unlink(missing_ok=True)
            await web.UnixSite(runner, str(sockPath)).start()
            try: os.chmod(sockPath, 0o660)
            except OSError: pass
            logger.info("Listening on unix socket {} (prefix='{}')", sockPath, args.gateway_prefix)
        else:
            await web.TCPSite(runner, args.host, args.port).start()
            logger.info("Listening on http://{}:{} (prefix='{}')", args.host, args.port, args.gateway_prefix)

        if peerMgr is not None:
            from app.config.cfg import cfg
            loop = asyncio.get_running_loop()
            scheduleSync = lambda *_: loop.create_task(peerMgr.sync())
            for item in (cfg.isPeerLinkEnabled, cfg.peerLinkPort, cfg.isLoopbackOnly):
                item.valueChanged.connect(scheduleSync)
            await peerMgr.sync()

        stopEvent = asyncio.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try: asyncio.get_running_loop().add_signal_handler(sig, stopEvent.set)
            except NotImplementedError: pass
        await stopEvent.wait()
    finally:
        if peerMgr is not None:
            await peerMgr.stop()
        await runner.cleanup()
        if sockPath is not None: sockPath.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    env = getPlatformEnv()
    if env.bundledRuntimesDir and env.bundledRuntimesDir.is_dir():
        curPath = os.environ.get("PATH", "")
        bundled = str(env.bundledRuntimesDir)
        if bundled not in curPath.split(os.pathsep):
            os.environ["PATH"] = f"{bundled}{os.pathsep}{curPath}" if curPath else bundled

    parser = argparse.ArgumentParser(description="Ghost Downloader NAS Backend Server (fnOS / Docker)")
    parser.add_argument("--unix-socket", default=os.environ.get("GD_UNIX_SOCKET", ""))
    parser.add_argument("--host", default=env.webHost)
    parser.add_argument("--port", type=int, default=env.webPort)
    parser.add_argument("--gateway-prefix", default=os.environ.get("GATEWAY_PREFIX", ""))
    parser.add_argument("--static-dir", default=os.environ.get("GD_STATIC_DIR", ""))
    parser.add_argument("--dev-auth", action="store_true", default=os.environ.get("GD_DEV_AUTH", "").lower() in {"1", "true", "yes"})
    parser.add_argument("--no-engine", action="store_true")
    args = parser.parse_args(argv)
    if sys.platform.startswith("linux"):
        try:
            import uvloop  # type: ignore[import-not-found]
            uvloop.install()
        except ImportError:
            pass
    try: asyncio.run(_serve(args))
    except KeyboardInterrupt: pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
