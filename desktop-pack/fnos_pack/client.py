"""Deep-module fnOS NAS Peer Link client: discovery, pairing, WS state mirror, and RPC."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import AsyncIterator, Callable, Coroutine
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from loguru import logger
from PySide6.QtCore import QObject, Signal

from .task import NAS_TASK_PREFIX, NasTask

if TYPE_CHECKING:
    from app.services.coroutine_runner import CoroutineRunner
    from .config import FnosConfig


class NasRpcError(Exception):
    """Error returned by remote fnOS Bridge RPC."""

    def __init__(self, code: str, message: str, params: dict[str, Any] | None = None) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message
        self.params = params or {}


def _appVersion() -> str:
    try:
        from app.config.constants import VERSION
        return str(VERSION)
    except Exception:
        return "4.7.0"


def _unwrapEnvelope(payload: Any) -> Any:
    if isinstance(payload, dict) and "ok" in payload:
        if payload.get("ok"):
            return payload.get("data")
        err = payload.get("error") or {}
        raise NasRpcError(
            str(err.get("code") or "HTTP_ERROR"),
            str(err.get("message") or "请求失败"),
            err.get("params") if isinstance(err.get("params"), dict) else {},
        )
    return payload


def _localSubnetCandidates(priorityHost: str = "") -> list[str]:
    """Collect candidate IPv4 hosts in local /24 subnets, prioritizing configured host."""
    candidates: list[str] = []
    seen: set[str] = set()

    def addIp(ipStr: str) -> None:
        s = ipStr.strip()
        if s and s not in seen:
            seen.add(s)
            candidates.append(s)

    if priorityHost:
        addIp(priorityHost)

    localIps: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            localIps.append(s.getsockname()[0])
    except OSError:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in localIps:
                localIps.append(ip)
    except OSError:
        pass

    networks: list[ipaddress.IPv4Network] = []
    seenNets: set[str] = set()
    for rawIp in localIps:
        try:
            addr = ipaddress.IPv4Address(rawIp)
        except ValueError:
            continue
        if addr.is_loopback or addr.is_link_local:
            continue
        net = ipaddress.IPv4Network(f"{addr}/24", strict=False)
        key = str(net)
        if key not in seenNets:
            seenNets.add(key)
            networks.append(net)

    for net in networks:
        for hostAddr in net.hosts():
            addIp(str(hostAddr))

    return candidates


async def _probeDiscoverHost(host: str, port: int, timeout: float) -> dict[str, Any] | None:
    """Fast raw-socket HTTP/1.1 GET /discover probe (no thread pool overhead, bypasses proxy)."""
    writer: asyncio.StreamWriter | None = None
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
        req = (
            f"GET /discover HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Connection: close\r\n"
            f"Accept: application/json\r\n\r\n"
        ).encode("ascii")
        writer.write(req)
        await asyncio.wait_for(writer.drain(), timeout=timeout)
        raw = await asyncio.wait_for(reader.read(16384), timeout=timeout)
    except Exception:
        return None
    finally:
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    if not raw or b"\r\n\r\n" not in raw:
        return None
    head, body = raw.split(b"\r\n\r\n", 1)
    firstLine = head.split(b"\r\n", 1)[0].decode("latin-1", errors="ignore")
    if " 200 " not in firstLine:
        return None
    try:
        data = _unwrapEnvelope(json.loads(body.decode("utf-8", errors="ignore")))
    except Exception:
        return None
    if not isinstance(data, dict) or data.get("service") != "ghost-downloader-fnos":
        return None
    return {
        "host": host,
        "port": int(data.get("port") or port),
        "hostname": str(data.get("hostname") or host),
        "version": str(data.get("version") or ""),
        "protocolVersion": int(data.get("protocolVersion") or 1),
        "pairRequired": bool(data.get("pairRequired", True)),
    }


class _WsAuthError(Exception):
    """Raised when Peer Link WebSocket handshake fails with HTTP 401/403."""

    def __init__(self, statusCode: int) -> None:
        super().__init__(f"WebSocket authentication failed (HTTP {statusCode})")
        self.statusCode = statusCode


_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _SimpleWsClient:
    """Zero-dependency pure-stdlib RFC 6455 asyncio WebSocket client (Nuitka-safe, bypasses proxy)."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        *,
        maxSize: int = 4 * 1024 * 1024,
        pingInterval: float = 20.0,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._maxSize = maxSize
        self._pingInterval = pingInterval
        self._sendLock = asyncio.Lock()
        self._closed = False
        self._pingTask: asyncio.Task | None = None

    @classmethod
    async def connect(
        cls,
        host: str,
        port: int,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        openTimeout: float = 10.0,
        maxSize: int = 4 * 1024 * 1024,
        pingInterval: float = 20.0,
    ) -> _SimpleWsClient:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=openTimeout)
        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            reqLines = [
                f"GET {path} HTTP/1.1",
                f"Host: {host}:{port}",
                "Upgrade: websocket",
                "Connection: Upgrade",
                f"Sec-WebSocket-Key: {key}",
                "Sec-WebSocket-Version: 13",
            ]
            for k, v in (headers or {}).items():
                reqLines.append(f"{k}: {v}")
            reqLines.append("")
            reqLines.append("")
            writer.write("\r\n".join(reqLines).encode("utf-8"))
            await asyncio.wait_for(writer.drain(), timeout=openTimeout)

            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=openTimeout)
            lines = head.decode("latin-1", errors="ignore").split("\r\n")
            statusParts = lines[0].split(" ", 2)
            statusCode = int(statusParts[1]) if len(statusParts) >= 2 and statusParts[1].isdigit() else 0
            if statusCode in (401, 403):
                raise _WsAuthError(statusCode)
            if statusCode != 101:
                raise ConnectionError(f"WS 握手失败 (HTTP {statusCode})")

            respHeaders: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    hk, hv = line.split(":", 1)
                    respHeaders[hk.strip().lower()] = hv.strip()
            expectedAccept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
            if respHeaders.get("sec-websocket-accept") != expectedAccept:
                raise ConnectionError("WS 握手校验失败 (Sec-WebSocket-Accept 不匹配)")

            client = cls(reader, writer, maxSize=maxSize, pingInterval=pingInterval)
            if pingInterval > 0:
                client._pingTask = asyncio.get_running_loop().create_task(client._heartbeatLoop())
            return client
        except Exception:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            raise

    async def _heartbeatLoop(self) -> None:
        try:
            while not self._closed:
                await asyncio.sleep(self._pingInterval)
                if self._closed:
                    break
                await self._sendFrame(0x9, b"")
        except (asyncio.CancelledError, Exception):
            pass

    async def _sendFrame(self, opcode: int, payload: bytes) -> None:
        if self._closed:
            raise ConnectionError("WebSocket 已关闭")
        length = len(payload)
        first = 0x80 | (opcode & 0x0F)
        if length < 126:
            header = struct.pack("!BB", first, 0x80 | length)
        elif length < 65536:
            header = struct.pack("!BBH", first, 0x80 | 126, length)
        else:
            header = struct.pack("!BBQ", first, 0x80 | 127, length)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        async with self._sendLock:
            if self._closed:
                raise ConnectionError("WebSocket 已关闭")
            self._writer.write(header + mask + masked)
            await self._writer.drain()

    async def send(self, text: str) -> None:
        await self._sendFrame(0x1, text.encode("utf-8"))

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._pingTask is not None and not self._pingTask.done():
            self._pingTask.cancel()
        try:
            # Best-effort normal closure frame (code 1000)
            mask = os.urandom(4)
            payload = struct.pack("!H", 1000)
            masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            self._writer.write(struct.pack("!BB", 0x88, 0x82) + mask + masked)
            await self._writer.drain()
        except Exception:
            pass
        try:
            self._writer.close()
            await self._writer.wait_closed()
        except Exception:
            pass

    async def __aiter__(self) -> AsyncIterator[str | bytes]:
        fragments: list[bytes] = []
        fragOpcode = 0x1
        while not self._closed:
            try:
                b0, b1 = await self._reader.readexactly(2)
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                break
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            try:
                if length == 126:
                    length = struct.unpack("!H", await self._reader.readexactly(2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", await self._reader.readexactly(8))[0]
                if length > self._maxSize:
                    raise ConnectionError("WebSocket frame exceeds max size")
                maskKey = await self._reader.readexactly(4) if masked else b""
                payload = await self._reader.readexactly(length) if length else b""
            except (asyncio.IncompleteReadError, ConnectionError, OSError):
                break
            if masked and payload:
                payload = bytes(b ^ maskKey[i & 3] for i, b in enumerate(payload))

            if opcode == 0x8:  # CLOSE
                await self.close()
                break
            if opcode == 0x9:  # PING
                try:
                    await self._sendFrame(0xA, payload)
                except Exception:
                    break
                continue
            if opcode == 0xA:  # PONG
                continue

            if opcode in (0x1, 0x2):
                fragOpcode = opcode
                fragments = [payload]
            elif opcode == 0x0:
                fragments.append(payload)
            else:
                continue

            if fin:
                data = b"".join(fragments)
                fragments.clear()
                yield data.decode("utf-8", errors="ignore") if fragOpcode == 0x1 else data


def _httpRequestSync(
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 15.0,
) -> tuple[int, bytes]:
    """Direct HTTP request bypassing system proxy (LAN Peer Link)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


_WIN_PLAYER_SPECS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    (
        "PotPlayer",
        ("PotPlayerMini64.exe", "PotPlayerMini.exe", "PotPlayer64.exe", "PotPlayer.exe"),
        (
            r"DAUM\PotPlayer\PotPlayerMini64.exe",
            r"DAUM\PotPlayer\PotPlayerMini.exe",
            r"DAUM\PotPlayer\PotPlayer64.exe",
            r"DAUM\PotPlayer\PotPlayer.exe",
            r"PotPlayer\PotPlayerMini64.exe",
            r"PotPlayer\PotPlayerMini.exe",
        ),
    ),
    (
        "VLC",
        ("vlc.exe",),
        (r"VideoLAN\VLC\vlc.exe",),
    ),
    (
        "mpv",
        ("mpv.exe", "mpvnet.exe"),
        (r"mpv\mpv.exe", r"mpv.net\mpvnet.exe"),
    ),
    (
        "MPC-BE",
        ("mpc-be64.exe", "mpc-be.exe"),
        (r"MPC-BE x64\mpc-be64.exe", r"MPC-BE\mpc-be.exe"),
    ),
    (
        "MPC-HC",
        ("mpc-hc64.exe", "mpc-hc.exe"),
        (r"MPC-HC\mpc-hc64.exe", r"MPC-HC\mpc-hc.exe", r"K-Lite Codec Pack\MPC-HC64\mpc-hc64.exe"),
    ),
)


def _friendlyPlayerName(playerPath: str) -> str:
    stem = Path(playerPath).stem.lower()
    if "potplayer" in stem:
        return "PotPlayer"
    if stem == "vlc":
        return "VLC"
    if stem in {"mpv", "mpvnet"}:
        return "mpv"
    if "mpc-be" in stem:
        return "MPC-BE"
    if "mpc-hc" in stem:
        return "MPC-HC"
    if stem == "iina":
        return "IINA"
    return Path(playerPath).stem or playerPath


def _winAppPathLookup(exeName: str) -> str | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
    except ImportError:
        return None
    subkeys = (
        rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exeName}",
        rf"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\{exeName}",
    )
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for subkey in subkeys:
            try:
                with winreg.OpenKey(root, subkey) as key:
                    val, _ = winreg.QueryValueEx(key, "")
                    candidate = str(val or "").strip().strip('"')
                    if candidate and Path(candidate).is_file():
                        return str(Path(candidate))
            except OSError:
                continue
    return None


def _winVendorRegistryPaths() -> list[tuple[str, str]]:
    if sys.platform != "win32":
        return []
    try:
        import winreg
    except ImportError:
        return []
    found: list[tuple[str, str]] = []
    checks = (
        ("PotPlayer", winreg.HKEY_CURRENT_USER, r"SOFTWARE\DAUM\PotPlayer64", "ProgramPath", None),
        ("PotPlayer", winreg.HKEY_CURRENT_USER, r"SOFTWARE\DAUM\PotPlayer", "ProgramPath", None),
        ("VLC", winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\VideoLAN\VLC", "InstallDir", "vlc.exe"),
        ("VLC", winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\VideoLAN\VLC", "InstallDir", "vlc.exe"),
    )
    for name, root, subkey, valName, appendExe in checks:
        try:
            with winreg.OpenKey(root, subkey) as key:
                val, _ = winreg.QueryValueEx(key, valName)
                raw = str(val or "").strip().strip('"')
                if not raw:
                    continue
                p = Path(raw) / appendExe if appendExe else Path(raw)
                if p.is_file():
                    found.append((name, str(p)))
        except OSError:
            continue
    return found


def detectLocalPlayers(customPath: str = "") -> list[dict[str, str]]:
    """Detect installed local media players (PotPlayer/VLC/mpv/MPC-BE/MPC-HC/IINA) using stdlib only."""
    results: list[dict[str, str]] = []
    seenPaths: set[str] = set()
    seenNames: set[str] = set()

    def _norm(p: str) -> str:
        try:
            resolved = str(Path(p).resolve())
        except OSError:
            resolved = p
        return resolved.lower() if sys.platform == "win32" else resolved

    def _add(name: str, path: str, *, allowDupName: bool = False) -> None:
        clean = str(path or "").strip().strip('"')
        if not clean:
            return
        p = Path(clean)
        exists = p.is_dir() if (sys.platform == "darwin" and clean.endswith(".app")) else p.is_file()
        if not exists:
            return
        normPath = _norm(clean)
        if normPath in seenPaths:
            return
        if not allowDupName and name in seenNames:
            return
        seenPaths.add(normPath)
        seenNames.add(name)
        results.append({"name": name, "path": str(p)})

    if customPath and customPath.strip():
        _add(_friendlyPlayerName(customPath.strip()), customPath.strip(), allowDupName=True)

    if sys.platform == "win32":
        for name, path in _winVendorRegistryPaths():
            _add(name, path)

        baseDirs = [
            Path(d)
            for envKey in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
            if (d := os.environ.get(envKey))
        ]
        if localApp := os.environ.get("LOCALAPPDATA"):
            baseDirs.append(Path(localApp) / "Programs")

        for name, exes, relPaths in _WIN_PLAYER_SPECS:
            if name in seenNames:
                continue
            for exe in exes:
                if hit := _winAppPathLookup(exe):
                    _add(name, hit)
                    break
            if name in seenNames:
                continue
            for base in baseDirs:
                for rel in relPaths:
                    candidate = base / rel
                    if candidate.is_file():
                        _add(name, str(candidate))
                        break
                if name in seenNames:
                    break
            if name in seenNames:
                continue
            for exe in exes:
                if hit := shutil.which(exe):
                    _add(name, hit)
                    break
    elif sys.platform == "darwin":
        appRoots = [Path("/Applications"), Path.home() / "Applications"]
        for name, appName in (("IINA", "IINA.app"), ("VLC", "VLC.app"), ("mpv", "mpv.app")):
            for root in appRoots:
                candidate = root / appName
                if candidate.is_dir():
                    _add(name, str(candidate))
                    break
        for name, exe in (("mpv", "mpv"), ("VLC", "vlc")):
            if hit := shutil.which(exe):
                _add(name, hit)
    else:
        for name, exe in (("mpv", "mpv"), ("VLC", "vlc"), ("Celluloid", "celluloid"), ("SMPlayer", "smplayer")):
            if hit := shutil.which(exe):
                _add(name, hit)

    return results


def launchExternalPlayer(playerPath: str, streamUrl: str) -> None:
    """Launch a local media player non-blockingly to stream a remote NAS video URL."""
    cleanPlayer = str(playerPath or "").strip().strip('"')
    cleanUrl = str(streamUrl or "").strip()
    if not cleanPlayer:
        raise ValueError("未指定本地播放器路径")
    if not cleanUrl:
        raise ValueError("流媒体播放地址为空")

    if sys.platform == "darwin" and cleanPlayer.endswith(".app"):
        subprocess.Popen(["open", "-a", cleanPlayer, cleanUrl], close_fds=True, start_new_session=True)
        return
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
        subprocess.Popen([cleanPlayer, cleanUrl], close_fds=True, creationflags=flags)
        return
    subprocess.Popen([cleanPlayer, cleanUrl], close_fds=True, start_new_session=True)


class NasClient(QObject):
    """Deep module managing fnOS Peer Link discovery, pairing, WS sync, and RPC."""

    connectionChanged = Signal(bool, str)
    tasksChanged = Signal()
    taskProgressChanged = Signal(list)
    draftChanged = Signal(dict)
    noticeReceived = Signal(dict)
    remoteSettingsChanged = Signal(dict)
    remotePackSettingsChanged = Signal(dict)
    runtimesChanged = Signal(list)
    pcSettingsSynced = Signal(dict)

    SYNCABLE_GENERAL_KEYS: tuple[str, ...] = (
        "preBlockNum",
        "maxTaskNum",
        "nameConflict",
        "isSpeedLimitEnabled",
        "speedLimitation",
        "shouldVerifySsl",
        "autoSpeedUp",
        "shouldPreserveLastModified",
        "shouldDeleteFilesOnRemove",
        "maxReassignSize",
        "clientProfile",
        "shouldUseSystemDns",
    )
    _EXCLUDED_SYNC_SUBSTRINGS: tuple[str, ...] = (
        "folder",
        "path",
        "dir",
        "file",
        "proxy",
        "cookiefile",
        "cookiesfile",
        "token",
        "secret",
        "password",
        "port",
        "host",
        "binary",
        "exec",
        "associate",
        "register",
        "window",
        "theme",
        "geometry",
        "autorun",
        "login",
        "tray",
        "dock",
        "dpi",
        "oobe",
        "clipboard",
        "peer",
        "browser",
        "aria2",
        "update",
    )

    def __init__(
        self,
        config: FnosConfig,
        runner: CoroutineRunner | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._runner = runner

        self._isConnected = False
        self._isConnecting = False
        self._isReconnecting = False
        self._statusText = "未连接"
        self._tasksById: dict[str, NasTask] = {}
        self._taskOrder: list[str] = []
        self._draftState: dict[str, Any] = {}
        self._roots: list[dict[str, Any]] = []
        self._defaultRoot = ""
        self._remoteSettings: dict[str, Any] = {}
        self._remotePackSettings: dict[str, dict[str, Any]] = {}
        self._runtimes: list[dict[str, Any]] = []
        self._lastSyncSummary: dict[str, Any] = {}

        self._ws: Any = None
        self._wsTask: asyncio.Task | None = None
        self._wsWorkId: str | None = None
        self._shouldReconnect = False
        self._connGen = 0
        self._pendingRpcs: dict[str, asyncio.Future[Any]] = {}

    # ── properties ──

    @property
    def isConnected(self) -> bool:
        return self._isConnected

    @property
    def isConnecting(self) -> bool:
        return self._isConnecting

    @property
    def isReconnecting(self) -> bool:
        return self._isReconnecting

    @property
    def hasCredentials(self) -> bool:
        return bool(self.host and str(self._config.token.value or "").strip())

    @property
    def statusText(self) -> str:
        return self._statusText

    @property
    def hostname(self) -> str:
        return str(self._config.hostname.value or self._config.host.value or "")

    @property
    def host(self) -> str:
        return str(self._config.host.value or "").strip()

    @property
    def port(self) -> int:
        return int(self._config.port.value or 14371)

    @property
    def tasks(self) -> list[NasTask]:
        return [self._tasksById[tid] for tid in self._taskOrder if tid in self._tasksById]

    @property
    def draftState(self) -> dict[str, Any]:
        return dict(self._draftState)

    @property
    def roots(self) -> list[dict[str, Any]]:
        return list(self._roots)

    @property
    def defaultRoot(self) -> str:
        return self._defaultRoot

    @property
    def remoteSettings(self) -> dict[str, Any]:
        return dict(self._remoteSettings)

    @property
    def remotePackSettings(self) -> dict[str, dict[str, Any]]:
        return {k: dict(v) for k, v in self._remotePackSettings.items()}

    @property
    def runtimes(self) -> list[dict[str, Any]]:
        return list(self._runtimes)

    @property
    def lastSyncSummary(self) -> dict[str, Any]:
        return dict(self._lastSyncSummary)

    def taskById(self, taskId: str) -> NasTask | None:
        if taskId in self._tasksById:
            return self._tasksById[taskId]
        prefixed = taskId if taskId.startswith(NAS_TASK_PREFIX) else f"{NAS_TASK_PREFIX}{taskId}"
        return self._tasksById.get(prefixed)

    # ── runner / thread-safety helpers ──

    def runAsync(
        self,
        coro: Coroutine[Any, Any, Any],
        done: Callable[..., object] | None = None,
        failed: Callable[..., object] | None = None,
        owner: QObject | None = None,
    ) -> str | asyncio.Task:
        """Submit an async coroutine onto GD3 CoroutineRunner (or current asyncio loop)."""
        if self._runner is not None:
            return self._runner.submit(coro, done=done, failed=failed, owner=owner)
        task = asyncio.ensure_future(coro)
        if done or failed:
            def _onDone(t: asyncio.Task) -> None:
                if t.cancelled():
                    return
                exc = t.exception()
                if exc is not None:
                    if failed:
                        failed(exc)
                elif done:
                    done(t.result())
            task.add_done_callback(_onDone)
        return task

    def _emitSignal(self, signal: Any, *args: Any) -> None:
        if self._runner is not None:
            self._runner.post(signal.emit, *args)
        else:
            signal.emit(*args)

    def _setConnectionState(
        self,
        connected: bool,
        statusText: str,
        *,
        connecting: bool = False,
        reconnecting: bool = False,
    ) -> None:
        changed = (
            (connected != self._isConnected)
            or (connecting != self._isConnecting)
            or (reconnecting != self._isReconnecting)
            or (statusText != self._statusText)
        )
        self._isConnected = connected
        self._isConnecting = connecting
        self._isReconnecting = reconnecting
        self._statusText = statusText
        if changed:
            self._emitSignal(self.connectionChanged, connected, statusText)

    def _baseHttpUrl(self, host: str | None = None, port: int | None = None) -> str:
        h = (host if host is not None else self.host).strip()
        p = int(port if port is not None else self.port)
        return f"http://{h}:{p}"

    def _authHeaders(self) -> dict[str, str]:
        token = str(self._config.token.value or "").strip()
        return {"Authorization": f"Bearer {token}"} if token else {}

    # ── LAN discovery & pairing ──

    async def discoverLan(self, timeout: float = 1.5, port: int | None = None) -> list[dict[str, Any]]:
        """Concurrently scan local /24 subnet (configured host first) for fnOS Peer Link devices."""
        scanPort = int(port or self.port or 14371)
        candidates = _localSubnetCandidates(priorityHost=self.host)
        if not candidates:
            return []

        sem = asyncio.Semaphore(64)

        async def scanOne(ip: str) -> dict[str, Any] | None:
            async with sem:
                return await _probeDiscoverHost(ip, scanPort, timeout)

        results = await asyncio.gather(*(scanOne(ip) for ip in candidates), return_exceptions=True)
        found: list[dict[str, Any]] = []
        seenHosts: set[str] = set()
        for item in results:
            if isinstance(item, dict) and item["host"] not in seenHosts:
                seenHosts.add(item["host"])
                found.append(item)
        return found

    async def requestPair(
        self,
        host: str,
        port: int = 14371,
        clientName: str | None = None,
        timeout: float = 65.0,
    ) -> dict[str, Any]:
        """Request one-click pairing on fnOS WebUI; persists credentials & connects on approval."""
        cleanHost = host.strip()
        cleanPort = int(port or 14371)
        payload = json.dumps({
            "clientName": (clientName or socket.gethostname() or "Ghost Downloader PC").strip(),
            "version": _appVersion(),
        }, ensure_ascii=False).encode("utf-8")

        url = f"{self._baseHttpUrl(cleanHost, cleanPort)}/api/peer/pair"
        status, raw = await asyncio.to_thread(
            _httpRequestSync,
            "POST",
            url,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            body=payload,
            timeout=timeout,
        )
        try:
            data = _unwrapEnvelope(json.loads(raw.decode("utf-8", errors="ignore")))
        except NasRpcError as exc:
            return {"approved": False, "token": None, "hostname": "", "reason": exc.message}
        except Exception:
            return {"approved": False, "token": None, "hostname": "", "reason": f"HTTP {status}"}

        if not isinstance(data, dict):
            return {"approved": False, "token": None, "hostname": "", "reason": f"无效响应 (HTTP {status})"}

        approved = bool(data.get("approved"))
        token = str(data.get("token") or "").strip() if approved else None
        hostname = str(data.get("hostname") or cleanHost)
        result = {
            "approved": approved,
            "token": token,
            "hostname": hostname,
            "reason": data.get("reason"),
        }
        if approved and token:
            if self._runner is not None:
                self._runner.post(
                    self._config.updateConnection,
                    host=cleanHost,
                    port=cleanPort,
                    token=token,
                    hostname=hostname,
                )
            else:
                self._config.updateConnection(
                    host=cleanHost,
                    port=cleanPort,
                    token=token,
                    hostname=hostname,
                )
            await self.connect(
                host=cleanHost,
                port=cleanPort,
                token=token,
                hostname=hostname,
            )
        return result

    # ── WebSocket lifecycle ──

    _RECONNECT_DELAYS: tuple[int, ...] = (3, 5, 10, 15, 30)

    @staticmethod
    def _formatConnectError(exc: BaseException) -> str:
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
            return "连接超时"
        if isinstance(exc, ConnectionRefusedError):
            return "连接被拒绝"
        if isinstance(exc, socket.gaierror):
            return "地址无法解析"
        if isinstance(exc, OSError):
            return "主机不可达"
        msg = str(exc).strip()
        return msg or type(exc).__name__

    async def connect(
        self,
        *,
        host: str | None = None,
        port: int | None = None,
        token: str | None = None,
        hostname: str | None = None,
    ) -> None:
        """Start persistent Peer Link WebSocket connection, cancelling any prior attempt immediately."""
        targetHost = (host if host is not None else self.host).strip()
        targetPort = int(port if port is not None else self.port)
        targetToken = (token if token is not None else str(self._config.token.value or "")).strip()
        targetHostname = (hostname if hostname is not None else self.hostname).strip()

        self._connGen += 1
        gen = self._connGen

        if not targetHost:
            self._shouldReconnect = False
            await self._stopWsLoop(clearTasks=False)
            self._setConnectionState(False, "未配置 NAS 连接", connecting=False, reconnecting=False)
            return
        if not targetToken:
            self._shouldReconnect = False
            await self._stopWsLoop(clearTasks=False)
            self._setConnectionState(False, "未配置配对 Token", connecting=False, reconnecting=False)
            return

        await self._stopWsLoop(clearTasks=False)
        if gen != self._connGen:
            return

        self._shouldReconnect = True
        self._setConnectionState(
            False,
            f"正在连接 {targetHost}:{targetPort}...",
            connecting=True,
            reconnecting=False,
        )
        self._wsTask = asyncio.get_running_loop().create_task(
            self._wsLoop(
                gen,
                overrideHost=targetHost if host is not None else None,
                overridePort=targetPort if port is not None else None,
                overrideToken=targetToken if token is not None else None,
                overrideHostname=targetHostname if hostname is not None else None,
            )
        )

    async def disconnect(self) -> None:
        """Close Peer Link WebSocket connection and stop auto-reconnect."""
        self._connGen += 1
        self._shouldReconnect = False
        await self._stopWsLoop(clearTasks=True)
        self._setConnectionState(False, "已断开连接", connecting=False, reconnecting=False)

    async def _stopWsLoop(self, *, clearTasks: bool) -> None:
        ws = self._ws
        self._ws = None
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass
        task = self._wsTask
        self._wsTask = None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        self._failPendingRpcs(ConnectionError("与 NAS 的连接已断开"))
        if clearTasks:
            hadTasks = bool(self._tasksById)
            self._tasksById.clear()
            self._taskOrder.clear()
            self._draftState = {}
            self._remoteSettings = {}
            self._remotePackSettings = {}
            self._runtimes = []
            if hadTasks:
                self._emitSignal(self.tasksChanged)
                self._emitSignal(self.draftChanged, {})
            self._emitSignal(self.remoteSettingsChanged, {})
            self._emitSignal(self.remotePackSettingsChanged, {})
            self._emitSignal(self.runtimesChanged, [])

    async def _wsLoop(
        self,
        gen: int,
        *,
        overrideHost: str | None = None,
        overridePort: int | None = None,
        overrideToken: str | None = None,
        overrideHostname: str | None = None,
    ) -> None:
        backoffIdx = 0
        attempt = 0

        while self._shouldReconnect and gen == self._connGen:
            host = (overrideHost if overrideHost is not None else self.host).strip()
            port = int(overridePort if overridePort is not None else self.port)
            token = (overrideToken if overrideToken is not None else str(self._config.token.value or "")).strip()
            displayName = (overrideHostname if overrideHostname is not None else self.hostname).strip() or host

            if not host or not token:
                if gen == self._connGen:
                    self._shouldReconnect = False
                    self._setConnectionState(False, "未配置 NAS 连接", connecting=False, reconnecting=False)
                return

            if attempt > 0 and gen == self._connGen:
                self._setConnectionState(
                    False,
                    f"正在重连 {host}:{port}...",
                    connecting=True,
                    reconnecting=False,
                )
            attempt += 1

            clientName = urllib.parse.quote(socket.gethostname() or "Ghost Downloader PC", safe="")
            wsPath = f"/bridge?clientName={clientName}"
            ws: _SimpleWsClient | None = None
            wasConnected = False
            failReason = ""

            try:
                ws = await _SimpleWsClient.connect(
                    host,
                    port,
                    wsPath,
                    headers={"Authorization": f"Bearer {token}"},
                    openTimeout=5.0,
                    maxSize=4 * 1024 * 1024,
                    pingInterval=20.0,
                )
                if gen != self._connGen:
                    await ws.close()
                    return
                self._ws = ws
                wasConnected = True
                backoffIdx = 0
                # Once connected, stop using initial pairing overrides so future config edits take effect
                overrideHost = overridePort = overrideToken = overrideHostname = None
                self._setConnectionState(True, f"已连接 {displayName}", connecting=False, reconnecting=False)
                asyncio.create_task(self._safeInitialPull())
                async for rawMsg in ws:
                    if gen != self._connGen:
                        break
                    if isinstance(rawMsg, bytes):
                        rawMsg = rawMsg.decode("utf-8", errors="ignore")
                    self._handleWsMessage(rawMsg)
            except asyncio.CancelledError:
                break
            except _WsAuthError as exc:
                logger.warning("fnOS Peer Link WS auth failed: {}", repr(exc))
                if gen == self._connGen:
                    self._shouldReconnect = False
                    self._setConnectionState(
                        False,
                        "Token 无效或已失效，请重新配对或更新 Token",
                        connecting=False,
                        reconnecting=False,
                    )
                return
            except Exception as exc:
                failReason = self._formatConnectError(exc)
                logger.warning("fnOS Peer Link WS error (wasConnected={}): {}", wasConnected, repr(exc))
            finally:
                if ws is not None:
                    await ws.close()
                if gen == self._connGen:
                    self._ws = None
                    self._failPendingRpcs(ConnectionError("与 NAS 的连接已断开"))

            if not self._shouldReconnect or gen != self._connGen:
                break

            if wasConnected:
                backoffIdx = 0
                delay = self._RECONNECT_DELAYS[0]
                statusMsg = f"与 {displayName} 连接中断，{delay}s 后重连..."
            else:
                delay = self._RECONNECT_DELAYS[min(backoffIdx, len(self._RECONNECT_DELAYS) - 1)]
                backoffIdx = min(backoffIdx + 1, len(self._RECONNECT_DELAYS) - 1)
                reasonText = f"（{failReason}）" if failReason else ""
                statusMsg = f"无法连接到 {host}:{port}{reasonText}，{delay}s 后重试"

            self._setConnectionState(False, statusMsg, connecting=False, reconnecting=True)
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                break

    async def _safeInitialPull(self) -> None:
        try:
            await self.fetchRoots()
        except Exception as exc:
            logger.debug("fnOS fetchRoots failed: {}", repr(exc))
        for fn in (self.fetchRemoteSettings, self.fetchPackSettings, self.fetchRuntimes):
            if not self._isConnected:
                break
            try:
                await fn()
            except Exception as exc:
                logger.debug("fnOS initial pull {} failed: {}", fn.__name__, repr(exc))

    def _failPendingRpcs(self, error: Exception) -> None:
        for reqId, fut in list(self._pendingRpcs.items()):
            self._pendingRpcs.pop(reqId, None)
            if not fut.done():
                fut.set_exception(error)

    def _handleWsMessage(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(msg, dict):
            return

        msgType = msg.get("type")
        if msgType == "res":
            reqId = str(msg.get("id") or "")
            fut = self._pendingRpcs.pop(reqId, None)
            if fut is None or fut.done():
                return
            if msg.get("ok"):
                fut.set_result(msg.get("data"))
            else:
                err = msg.get("error") or {}
                fut.set_exception(NasRpcError(
                    str(err.get("code") or "RPC_ERROR"),
                    str(err.get("message") or "远程调用失败"),
                    err.get("params") if isinstance(err.get("params"), dict) else {},
                ))
            return

        if msgType == "state":
            key = msg.get("key")
            data = msg.get("data")
            if key == "tasks" and isinstance(data, list):
                self._applyTasksSnapshot(data)
            elif key == "taskProgress" and isinstance(data, dict):
                self._applyTaskProgress(data)
            elif key == "draftRemote" and isinstance(data, dict):
                self._draftState = data
                self._emitSignal(self.draftChanged, dict(data))
            elif key == "settings" and isinstance(data, dict):
                self._remoteSettings = dict(data)
                self._emitSignal(self.remoteSettingsChanged, dict(data))
            elif key == "packSettings" and isinstance(data, dict):
                self._remotePackSettings = {
                    str(k): dict(v) for k, v in data.items() if isinstance(v, dict)
                }
                self._emitSignal(self.remotePackSettingsChanged, self.remotePackSettings)
            elif key == "runtimes" and isinstance(data, list):
                self._runtimes = list(data)
                self._emitSignal(self.runtimesChanged, list(data))
            return

        if msgType == "event":
            if msg.get("key") == "notice":
                payload = msg.get("data")
                if not isinstance(payload, dict):
                    payload = {"kind": "notice", "data": payload}
                self._emitSignal(self.noticeReceived, payload)

    def _applyTasksSnapshot(self, items: list[dict[str, Any]]) -> None:
        nasHost = self.host
        nasHostname = self.hostname
        newById: dict[str, NasTask] = {}
        newOrder: list[str] = []

        for entry in items:
            if not isinstance(entry, dict):
                continue
            remoteId = str(entry.get("id") or "")
            if not remoteId:
                continue
            taskId = f"{NAS_TASK_PREFIX}{remoteId}"
            existing = self._tasksById.get(taskId)
            if existing is not None:
                existing.nasHost = nasHost
                existing.nasHostname = nasHostname
                existing.updateFromRemote(entry)
                newById[taskId] = existing
            else:
                newById[taskId] = NasTask.fromRemoteDict(entry, nasHost=nasHost, nasHostname=nasHostname)
            newOrder.append(taskId)

        self._tasksById = newById
        self._taskOrder = newOrder
        self._emitSignal(self.tasksChanged)

    def _applyTaskProgress(self, progressMap: dict[str, Any]) -> None:
        updated: list[NasTask] = []
        addedNew = False
        nasHost = self.host
        nasHostname = self.hostname

        for remoteId, entry in progressMap.items():
            if not isinstance(entry, dict):
                continue
            rid = str(entry.get("id") or remoteId)
            if not rid:
                continue
            taskId = f"{NAS_TASK_PREFIX}{rid}"
            task = self._tasksById.get(taskId)
            if task is None:
                task = NasTask.fromRemoteDict(entry, nasHost=nasHost, nasHostname=nasHostname)
                self._tasksById[taskId] = task
                self._taskOrder.append(taskId)
                addedNew = True
                updated.append(task)
            else:
                task.updateProgress(entry)
                updated.append(task)

        if addedNew:
            self._emitSignal(self.tasksChanged)
        if updated:
            self._emitSignal(self.taskProgressChanged, updated)

    # ── RPC & HTTP convenience methods ──

    async def rpc(self, name: str, *args: Any, timeout: float = 15.0) -> Any:
        """Send a Bridge RPC request over the active WebSocket and await its response."""
        ws = self._ws
        if ws is None or not self._isConnected:
            raise ConnectionError("未连接到飞牛 NAS")

        reqId = uuid4().hex[:12]
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        self._pendingRpcs[reqId] = fut
        frame = json.dumps({"type": "req", "id": reqId, "name": name, "args": list(args)}, ensure_ascii=False)
        try:
            await ws.send(frame)
            return await asyncio.wait_for(fut, timeout=timeout)
        except Exception as exc:
            self._pendingRpcs.pop(reqId, None)
            logger.warning("fnOS RPC {} failed: {}", name, repr(exc))
            raise

    def playerUrl(self, remoteId: str) -> str:
        """Build authenticated Peer Link HTML5 player URL for a completed NAS video task."""
        rid = urllib.parse.quote(str(remoteId or "").strip(), safe="")
        token = str(self._config.token.value or "").strip()
        query = f"?token={urllib.parse.quote(token, safe='')}" if token else ""
        return f"{self._baseHttpUrl()}/api/tasks/{rid}/player{query}"

    def streamUrl(self, remoteId: str) -> str:
        """Build authenticated Peer Link direct Range stream URL for a completed NAS video task."""
        rid = urllib.parse.quote(str(remoteId or "").strip(), safe="")
        token = str(self._config.token.value or "").strip()
        query = f"?token={urllib.parse.quote(token, safe='')}" if token else ""
        return f"{self._baseHttpUrl()}/api/tasks/{rid}/stream{query}"

    async def parseUrls(self, urls: list[str]) -> Any:
        cleaned = [u.strip() for u in urls if isinstance(u, str) and u.strip()]
        return await self.rpc("parse", "\n".join(cleaned), "remote")

    async def setDraft(self, url: str, op: str, payload: Any = None) -> Any:
        if op == "probe":
            return await self.rpc("probeDraft", url, payload, "remote")
        if op in {"setTrim", "setTimeRange", "setClip"}:
            if isinstance(payload, dict):
                start = int(payload.get("startTime", payload.get("start", 0)) or 0)
                end = int(payload.get("endTime", payload.get("end", 0)) or 0)
                extra: list[Any] = [start, end]
            elif isinstance(payload, (tuple, list)):
                extra = [int(x or 0) for x in payload[:2]]
            else:
                extra = [payload]
            return await self.rpc("setDraft", "remote", url, "setTrim", *extra)
        if op == "setControl":
            if isinstance(payload, dict):
                extra = [payload["id"], payload.get("value", "")]
            elif isinstance(payload, (tuple, list)):
                extra = list(payload)
            else:
                extra = [payload]
        elif isinstance(payload, tuple):
            extra = list(payload)
        elif payload is None:
            extra = []
        else:
            extra = [payload]
        return await self.rpc("setDraft", "remote", url, op, *extra)

    async def draftPreview(self, url: str) -> dict[str, Any]:
        """Fetch storyboard / preview sprite sheets for a remote draft item."""
        res = await self.rpc("draftPreview", url, "remote")
        return res if isinstance(res, dict) else {"sheets": []}

    async def setDraftOutputFolder(self, folder: str) -> Any:
        res = await self.rpc("setDraftOutputFolder", folder, "remote")
        if folder and folder.strip():
            if self._runner is not None:
                self._runner.post(self._config.setValue, self._config.lastNasFolder, folder.strip())
            else:
                self._config.setValue(self._config.lastNasFolder, folder.strip())
        return res

    async def setDraftSubworkerCount(self, count: int) -> Any:
        """Update pre-allocated thread / subworker count for the remote NAS draft."""
        return await self.rpc("setDraftSubworkerCount", int(count), "remote")

    setDraftBlockNum = setDraftSubworkerCount

    async def confirmDraft(self, autoStart: bool = True) -> Any:
        return await self.rpc("confirmDraft", bool(autoStart), "remote")

    async def clearDraft(self) -> Any:
        return await self.rpc("clearDraft", "remote")

    async def fetchRoots(self) -> dict[str, Any]:
        url = f"{self._baseHttpUrl()}/api/fs/roots"
        status, raw = await asyncio.to_thread(
            _httpRequestSync, "GET", url, headers=self._authHeaders(), timeout=10.0
        )
        if status >= 400:
            raise NasRpcError(f"HTTP_{status}", f"获取 NAS 根目录失败 (HTTP {status})")
        data = _unwrapEnvelope(json.loads(raw.decode("utf-8", errors="ignore")))
        if not isinstance(data, dict):
            data = {"roots": [], "defaultRoot": ""}
        self._roots = list(data.get("roots") or [])
        self._defaultRoot = str(data.get("defaultRoot") or data.get("defaultFolder") or "")
        return data

    async def listDir(self, path: str | None = None, *, dirsOnly: bool = True) -> dict[str, Any]:
        params: dict[str, str] = {}
        if path:
            params["path"] = path
        if dirsOnly:
            params["dirsOnly"] = "1"
        query = urllib.parse.urlencode(params)
        url = f"{self._baseHttpUrl()}/api/fs/list" + (f"?{query}" if query else "")
        status, raw = await asyncio.to_thread(
            _httpRequestSync, "GET", url, headers=self._authHeaders(), timeout=10.0
        )
        if status >= 400:
            raise NasRpcError(f"HTTP_{status}", f"读取 NAS 目录失败 (HTTP {status})")
        data = _unwrapEnvelope(json.loads(raw.decode("utf-8", errors="ignore")))
        return data if isinstance(data, dict) else {"path": path or "", "parent": None, "entries": []}

    async def fetchMediaBytes(self, mediaUrl: str, timeout: float = 10.0) -> bytes | None:
        if not mediaUrl or not mediaUrl.strip():
            return None
        rawUrl = mediaUrl.strip()
        if rawUrl.startswith(("http://", "https://")):
            fullUrl = rawUrl
        else:
            fullUrl = urllib.parse.urljoin(self._baseHttpUrl() + "/", rawUrl.lstrip("./"))
        try:
            status, body = await asyncio.to_thread(
                _httpRequestSync, "GET", fullUrl, headers=self._authHeaders(), timeout=timeout
            )
            return body if status == 200 and body else None
        except Exception:
            return None

    async def pauseTask(self, remoteId: str) -> Any:
        return await self.rpc("pause", remoteId)

    async def resumeTask(self, remoteId: str) -> Any:
        return await self.rpc("resume", remoteId)

    async def deleteTask(self, remoteId: str, deleteFile: bool = False) -> Any:
        return await self.rpc("delete", json.dumps([remoteId]), bool(deleteFile))

    async def redownloadTask(self, remoteId: str) -> Any:
        return await self.rpc("redownload", remoteId)

    # ── Remote settings, pack settings, runtimes & PC->NAS sync ──

    async def fetchRemoteSettings(self) -> dict[str, Any]:
        res = await self.rpc("settings")
        data = dict(res) if isinstance(res, dict) else {}
        self._remoteSettings = data
        self._emitSignal(self.remoteSettingsChanged, dict(data))
        return data

    async def fetchSettingRanges(self) -> dict[str, dict[str, int]]:
        res = await self.rpc("settingRanges")
        return dict(res) if isinstance(res, dict) else {}

    async def fetchPackSettings(self) -> dict[str, dict[str, Any]]:
        res = await self.rpc("packSettings")
        data = {str(k): dict(v) for k, v in res.items() if isinstance(v, dict)} if isinstance(res, dict) else {}
        self._remotePackSettings = data
        self._emitSignal(self.remotePackSettingsChanged, self.remotePackSettings)
        return self.remotePackSettings

    async def fetchPackUis(self) -> dict[str, Any]:
        res = await self.rpc("packUis")
        return dict(res) if isinstance(res, dict) else {}

    async def fetchRuntimes(self) -> list[dict[str, Any]]:
        res = await self.rpc("runtimes")
        data = list(res) if isinstance(res, list) else []
        self._runtimes = data
        self._emitSignal(self.runtimesChanged, list(data))
        return data

    async def refreshRuntimes(self) -> Any:
        return await self.rpc("refreshRuntimes")

    async def setRemoteSetting(self, key: str, value: Any) -> Any:
        return await self.rpc("setSetting", str(key), value)

    async def setRemotePackSetting(self, packId: str, key: str, value: Any) -> Any:
        return await self.rpc("setPackSetting", str(packId), str(key), value)

    async def installRuntime(self, runtimeId: str) -> Any:
        return await self.rpc("installRuntime", str(runtimeId))

    async def cancelRuntimeInstall(self, runtimeId: str) -> Any:
        return await self.rpc("cancelRuntimeInstall", str(runtimeId))

    async def uninstallRuntime(self, runtimeId: str) -> bool:
        res = await self.rpc("uninstallRuntime", str(runtimeId))
        return bool(res)

    @classmethod
    def isSyncableConfigItem(cls, key: str, item: Any) -> bool:
        """Return True if a local ConfigItem is safe to sync to NAS (no paths/files/proxies/UI)."""
        lower = key.lower()
        if any(bad in lower for bad in cls._EXCLUDED_SYNC_SUBSTRINGS):
            return False
        validator = getattr(item, "validator", None)
        if validator is not None:
            vName = type(validator).__name__.lower()
            if any(bad in vName for bad in ("folder", "file", "path", "proxy")):
                return False
        serializer = getattr(item, "serializer", None)
        if serializer is not None:
            sName = type(serializer).__name__.lower()
            if "path" in sName or "geometry" in sName:
                return False
        return True

    @staticmethod
    def _serializeSyncValue(value: Any) -> Any:
        if hasattr(value, "value") and not isinstance(value, (str, int, float, bool, list, dict)):
            return value.value
        return value

    async def syncSettingsFromPc(
        self,
        localCfg: Any = None,
        featureService: Any = None,
    ) -> dict[str, Any]:
        """Sync safe non-path PC general & pack settings to the connected NAS."""
        if not self._isConnected:
            raise ConnectionError("未连接到飞牛 NAS")
        if localCfg is None:
            from app.config.cfg import cfg as globalCfg
            localCfg = globalCfg

        remoteSettings = await self.fetchRemoteSettings()
        remotePackSettings = await self.fetchPackSettings()
        packUis = await self.fetchPackUis()

        generalTotal = 0
        generalUpdated = 0
        for key in self.SYNCABLE_GENERAL_KEYS:
            if key not in remoteSettings:
                continue
            item = getattr(localCfg, key, None)
            if item is None or not hasattr(item, "value"):
                continue
            if not self.isSyncableConfigItem(key, item):
                continue
            generalTotal += 1
            localVal = self._serializeSyncValue(item.value)
            if remoteSettings.get(key) != localVal:
                try:
                    await self.setRemoteSetting(key, localVal)
                    generalUpdated += 1
                except Exception as exc:
                    logger.warning("Sync general setting {} to NAS failed: {}", key, repr(exc))

        packOptionTotal = 0
        packOptionUpdated = 0
        syncedPackIds: set[str] = set()

        for packId, uiInfo in packUis.items():
            if not isinstance(uiInfo, dict) or packId in {"fnos_pack", "fnos"}:
                continue
            fields = uiInfo.get("fields")
            if not isinstance(fields, list):
                continue
            localPack = featureService.packById(packId) if featureService is not None and hasattr(featureService, "packById") else None
            localPackCfg = getattr(localPack, "config", None) if localPack is not None else None
            remotePackMap = remotePackSettings.get(packId) or {}

            for fieldInfo in fields:
                if not isinstance(fieldInfo, dict):
                    continue
                fieldKey = str(fieldInfo.get("key") or "")
                cfgKey = str(fieldInfo.get("cfgKey") or "")
                fieldType = str(fieldInfo.get("type") or "")
                if not fieldKey or fieldType == "folder":
                    continue
                if not self.isSyncableConfigItem(fieldKey, None) or (cfgKey and not self.isSyncableConfigItem(cfgKey, None)):
                    continue

                localItem = getattr(localPackCfg, fieldKey, None) if localPackCfg is not None else None
                if localItem is None and cfgKey:
                    localItem = getattr(localCfg, cfgKey, None)
                if localItem is None or not hasattr(localItem, "value"):
                    continue
                if not self.isSyncableConfigItem(fieldKey, localItem):
                    continue

                packOptionTotal += 1
                syncedPackIds.add(packId)
                localVal = self._serializeSyncValue(localItem.value)
                if remotePackMap.get(fieldKey) != localVal:
                    try:
                        await self.setRemotePackSetting(packId, fieldKey, localVal)
                        packOptionUpdated += 1
                    except Exception as exc:
                        logger.warning("Sync pack setting {}.{} to NAS failed: {}", packId, fieldKey, repr(exc))

        summary = {
            "generalCount": generalTotal,
            "packCount": len(syncedPackIds),
            "packOptionCount": packOptionTotal,
            "updatedCount": generalUpdated + packOptionUpdated,
            "timestamp": time.time(),
        }
        self._lastSyncSummary = summary
        self._emitSignal(self.pcSettingsSynced, dict(summary))
        return summary
