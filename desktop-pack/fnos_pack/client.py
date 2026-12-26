"""Deep-module fnOS / Docker NAS Peer Link client & multi-server cluster.

100% pure Python stdlib networking (zero third-party HTTP/WS/SOCKS dependencies):
- Endpoint URL parser: http/https, ws/wss, IPv4/IPv6, sub-path basePath, default ports
- TLS + SNI (with optional per-server allowInsecureTls) & RFC 1928 SOCKS5 dialer (EasyTier no-tun)
- Multi-network discovery: LAN /24 + Tailscale CLI + EasyTier CLI, deduplicated by serverId
- Pure-stdlib RFC 6455 asyncio WebSocket client with monotonic _connGen state machine
- Multi-server NasCluster aggregating tasks, drafts, runtimes, settings, and PC->NAS sync
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import time
import urllib.parse
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from loguru import logger
from PySide6.QtCore import QObject, Signal

from .config import ServerProfile
from .task import NAS_TASK_PREFIX, NasTask, makeNasTaskId

if TYPE_CHECKING:
    from app.services.coroutine_runner import CoroutineRunner
    from .config import FnosConfig


class NasRpcError(Exception):
    """Error returned by remote fnOS/Docker NAS Bridge RPC."""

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
        return "4.7.1"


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


# ── Endpoint parsing & pure-stdlib TLS / RFC 1928 SOCKS5 transport ──


@dataclass(frozen=True)
class Endpoint:
    """Normalized HTTP/WS endpoint supporting http/https, IPv4/IPv6, custom ports, and basePath."""

    scheme: str
    host: str
    port: int
    basePath: str = ""

    @classmethod
    def parse(cls, raw: str, *, defaultPort: int = 14371) -> Endpoint:
        cleaned = str(raw or "").strip()
        if not cleaned:
            return cls(scheme="http", host="", port=int(defaultPort), basePath="")

        hasScheme = "://" in cleaned
        toParse = cleaned if hasScheme else f"http://{cleaned}"
        parsed = urllib.parse.urlsplit(toParse)

        scheme = (parsed.scheme or "http").lower()
        if scheme == "wss":
            scheme = "https"
        elif scheme == "ws" or scheme not in {"http", "https"}:
            scheme = "http"

        host = (parsed.hostname or "").strip()
        if parsed.port is not None:
            port = int(parsed.port)
        elif hasScheme:
            port = 443 if scheme == "https" else 80
        else:
            port = int(defaultPort)

        path = (parsed.path or "").strip()
        if path in {"", "/"}:
            basePath = ""
        else:
            basePath = "/" + path.strip("/")

        return cls(scheme=scheme, host=host, port=port, basePath=basePath)

    @classmethod
    def fromHostPort(cls, host: str, port: int = 14371) -> Endpoint:
        cleaned = str(host or "").strip()
        if "://" in cleaned:
            return cls.parse(cleaned, defaultPort=port)
        if not cleaned:
            return cls(scheme="http", host="", port=int(port or 14371), basePath="")
        bare = cleaned.strip("[]")
        return cls(scheme="http", host=bare, port=int(port or 14371), basePath="")

    @property
    def isValid(self) -> bool:
        return bool(self.host) and 1 <= self.port <= 65535

    @property
    def isTls(self) -> bool:
        return self.scheme == "https"

    @property
    def wsScheme(self) -> str:
        return "wss" if self.isTls else "ws"

    @property
    def isIpv6(self) -> bool:
        return ":" in self.host

    @property
    def hostLiteral(self) -> str:
        return f"[{self.host}]" if self.isIpv6 else self.host

    @property
    def isDefaultPort(self) -> bool:
        return (self.isTls and self.port == 443) or (not self.isTls and self.port == 80)

    @property
    def hostHeader(self) -> str:
        return self.hostLiteral if self.isDefaultPort else f"{self.hostLiteral}:{self.port}"

    @property
    def baseUrl(self) -> str:
        if not self.host:
            return ""
        return f"{self.scheme}://{self.hostHeader}{self.basePath}"

    @property
    def isPrivateHost(self) -> bool:
        if not self.host:
            return False
        try:
            addr = ipaddress.ip_address(self.host)
            return bool(addr.is_private or addr.is_loopback or addr.is_link_local)
        except ValueError:
            lower = self.host.lower()
            return lower == "localhost" or lower.endswith((".local", ".lan", ".ts.net"))

    def httpPath(self, relPath: str) -> str:
        rel = "/" + str(relPath or "").lstrip("/")
        return f"{self.basePath}{rel}" if self.basePath else rel

    def httpUrl(self, relPath: str) -> str:
        if not self.host:
            return ""
        rel = "/" + str(relPath or "").lstrip("/")
        return f"{self.baseUrl}{rel}"


def _buildSslContext(allowInsecureTls: bool) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if allowInsecureTls:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _parseSocks5Proxy(raw: str) -> tuple[str, int] | None:
    cleaned = str(raw or "").strip()
    if not cleaned:
        return None
    toParse = cleaned if "://" in cleaned else f"socks5://{cleaned}"
    parsed = urllib.parse.urlsplit(toParse)
    host = (parsed.hostname or "").strip()
    port = parsed.port
    if not host or port is None or not (1 <= port <= 65535):
        return None
    return host, int(port)


async def _socks5Handshake(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    targetHost: str,
    targetPort: int,
    timeout: float,
) -> None:
    """RFC 1928 SOCKS5 CONNECT handshake (no-auth, IPv4/IPv6/domain)."""
    writer.write(b"\x05\x01\x00")
    await asyncio.wait_for(writer.drain(), timeout=timeout)
    greeting = await asyncio.wait_for(reader.readexactly(2), timeout=timeout)
    if greeting[0] != 0x05 or greeting[1] != 0x00:
        raise ConnectionError(f"SOCKS5 握手被拒绝 (ver={greeting[0]}, method={greeting[1]})")

    try:
        addr = ipaddress.ip_address(targetHost)
        if isinstance(addr, ipaddress.IPv4Address):
            addrPart = b"\x01" + addr.packed
        else:
            addrPart = b"\x04" + addr.packed
    except ValueError:
        hostBytes = targetHost.encode("idna")
        if len(hostBytes) > 255:
            raise ConnectionError("SOCKS5 目标域名过长")
        addrPart = b"\x03" + bytes([len(hostBytes)]) + hostBytes

    req = b"\x05\x01\x00" + addrPart + struct.pack("!H", int(targetPort))
    writer.write(req)
    await asyncio.wait_for(writer.drain(), timeout=timeout)

    head = await asyncio.wait_for(reader.readexactly(4), timeout=timeout)
    if head[0] != 0x05 or head[1] != 0x00:
        raise ConnectionError(f"SOCKS5 代理连接目标失败 (code={head[1]})")
    atyp = head[3]
    if atyp == 0x01:
        await asyncio.wait_for(reader.readexactly(4 + 2), timeout=timeout)
    elif atyp == 0x04:
        await asyncio.wait_for(reader.readexactly(16 + 2), timeout=timeout)
    elif atyp == 0x03:
        dlen = (await asyncio.wait_for(reader.readexactly(1), timeout=timeout))[0]
        await asyncio.wait_for(reader.readexactly(dlen + 2), timeout=timeout)
    else:
        raise ConnectionError(f"SOCKS5 未知地址类型 ({atyp})")


async def _openStream(
    host: str,
    port: int,
    *,
    useTls: bool = False,
    allowInsecureTls: bool = False,
    socks5Proxy: str = "",
    timeout: float = 10.0,
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Open TCP/TLS stream directly or through an RFC 1928 SOCKS5 proxy."""
    proxySpec = _parseSocks5Proxy(socks5Proxy)
    if proxySpec is not None:
        pHost, pPort = proxySpec
        reader, writer = await asyncio.wait_for(asyncio.open_connection(pHost, pPort), timeout=timeout)
        try:
            await _socks5Handshake(reader, writer, host, port, timeout)
            if useTls:
                sslCtx = _buildSslContext(allowInsecureTls)
                await asyncio.wait_for(
                    writer.start_tls(sslCtx, server_hostname=host),
                    timeout=timeout,
                )
            return reader, writer
        except Exception:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            raise

    sslCtx = _buildSslContext(allowInsecureTls) if useTls else None
    serverHostname = host if useTls else None
    return await asyncio.wait_for(
        asyncio.open_connection(host, port, ssl=sslCtx, server_hostname=serverHostname),
        timeout=timeout,
    )


async def _readChunkedBody(reader: asyncio.StreamReader, timeout: float, maxBytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        sizeLine = await asyncio.wait_for(reader.readline(), timeout=timeout)
        if not sizeLine:
            break
        sizeHex = sizeLine.split(b";", 1)[0].strip()
        if not sizeHex:
            continue
        size = int(sizeHex, 16)
        if size == 0:
            # Consume trailing CRLF / trailer headers
            while True:
                trailer = await asyncio.wait_for(reader.readline(), timeout=timeout)
                if trailer in (b"", b"\r\n", b"\n"):
                    break
            break
        total += size
        if total > maxBytes:
            raise ConnectionError("HTTP chunked response exceeds max size")
        data = await asyncio.wait_for(reader.readexactly(size), timeout=timeout)
        chunks.append(data)
        await asyncio.wait_for(reader.readexactly(2), timeout=timeout)  # trailing \r\n
    return b"".join(chunks)


async def _httpRequestAsync(
    endpoint: Endpoint,
    method: str,
    relPath: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: float = 15.0,
    allowInsecureTls: bool = False,
    socks5Proxy: str = "",
    maxBytes: int = 16 * 1024 * 1024,
) -> tuple[int, bytes]:
    """Pure-stdlib async HTTP/1.1 client supporting TLS, IPv6, basePath, chunked & SOCKS5."""
    if not endpoint.isValid:
        raise ConnectionError("未配置有效的 NAS 地址")

    reader, writer = await _openStream(
        endpoint.host,
        endpoint.port,
        useTls=endpoint.isTls,
        allowInsecureTls=allowInsecureTls,
        socks5Proxy=socks5Proxy,
        timeout=timeout,
    )
    try:
        reqHeaders = {
            "Host": endpoint.hostHeader,
            "Connection": "close",
            "Accept": "*/*",
        }
        if headers:
            reqHeaders.update(headers)
        if body is not None:
            reqHeaders["Content-Length"] = str(len(body))

        path = endpoint.httpPath(relPath)
        headLines = [f"{method.upper()} {path} HTTP/1.1"]
        for hk, hv in reqHeaders.items():
            headLines.append(f"{hk}: {hv}")
        headLines.append("")
        headLines.append("")
        rawReq = "\r\n".join(headLines).encode("utf-8") + (body or b"")
        writer.write(rawReq)
        await asyncio.wait_for(writer.drain(), timeout=timeout)

        rawHead = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=timeout)
        lines = rawHead.decode("latin-1", errors="ignore").split("\r\n")
        statusParts = lines[0].split(" ", 2)
        statusCode = int(statusParts[1]) if len(statusParts) >= 2 and statusParts[1].isdigit() else 0

        respHeaders: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                respHeaders[k.strip().lower()] = v.strip()

        if "chunked" in respHeaders.get("transfer-encoding", "").lower():
            respBody = await _readChunkedBody(reader, timeout, maxBytes)
        elif "content-length" in respHeaders and respHeaders["content-length"].isdigit():
            contentLen = int(respHeaders["content-length"])
            if contentLen > maxBytes:
                raise ConnectionError("HTTP response exceeds max size")
            respBody = await asyncio.wait_for(reader.readexactly(contentLen), timeout=timeout) if contentLen else b""
        else:
            chunks: list[bytes] = []
            total = 0
            while True:
                part = await asyncio.wait_for(reader.read(65536), timeout=timeout)
                if not part:
                    break
                total += len(part)
                if total > maxBytes:
                    raise ConnectionError("HTTP response exceeds max size")
                chunks.append(part)
            respBody = b"".join(chunks)

        return statusCode, respBody
    finally:
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


# ── Multi-network discovery (LAN / Tailscale / EasyTier) ──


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


async def _runCliJson(args: list[str], timeout: float = 2.5) -> Any:
    creationFlags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=creationFlags,
        )
    except OSError:
        return None
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except (asyncio.TimeoutError, Exception):
        try:
            proc.kill()
        except Exception:
            pass
        return None
    if proc.returncode != 0 or not stdout:
        return None
    try:
        return json.loads(stdout.decode("utf-8", errors="ignore"))
    except json.JSONDecodeError:
        return None


_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


async def _arpNeighborHosts(timeout: float = 0.8) -> list[str]:
    """Read OS ARP cache (`arp -a`) in <30ms to prioritize live LAN neighbors."""
    exe = shutil.which("arp")
    if not exe:
        return []
    creationFlags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = await asyncio.create_subprocess_exec(
            exe, "-a",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=creationFlags,
        )
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except Exception:
        return []
    if not stdout:
        return []

    text = stdout.decode("utf-8", errors="ignore")
    found: list[str] = []
    seen: set[str] = set()
    for match in _IPV4_RE.findall(text):
        if match in seen:
            continue
        try:
            addr = ipaddress.IPv4Address(match)
        except ValueError:
            continue
        if (
            addr.is_loopback
            or addr.is_multicast
            or addr.is_link_local
            or addr.is_unspecified
            or match.endswith(".255")
            or match.endswith(".0")
        ):
            continue
        seen.add(match)
        found.append(match)
    return found


async def _discoverTailscaleCandidates() -> list[tuple[str, str, dict[str, Any]]]:
    exe = shutil.which("tailscale")
    if not exe and sys.platform == "win32":
        for p in (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tailscale" / "tailscale.exe",
        ):
            if p.is_file():
                exe = str(p)
                break
    if not exe:
        return []

    data = await _runCliJson([exe, "status", "--json"], timeout=1.5)
    if not isinstance(data, dict):
        return []
    peers = data.get("Peer")
    if not isinstance(peers, dict):
        return []

    out: list[tuple[str, str, dict[str, Any]]] = []
    for peer in peers.values():
        if not isinstance(peer, dict) or not peer.get("Online"):
            continue
        ips = peer.get("TailscaleIPs") or []
        ipv4 = next((str(ip) for ip in ips if isinstance(ip, str) and "." in ip), "")
        dnsName = str(peer.get("DNSName") or "").rstrip(".")
        target = ipv4 or dnsName
        if target:
            extra: dict[str, Any] = {}
            if dnsName:
                extra["dnsName"] = dnsName
            out.append((target, "Tailscale", extra))
    return out


async def _discoverEasyTierCandidates() -> list[tuple[str, str, dict[str, Any]]]:
    exe = shutil.which("easytier-cli")
    if not exe:
        return []
    data = await _runCliJson([exe, "-p", "127.0.0.1:15888", "-o", "json", "peer"], timeout=1.5)
    if not isinstance(data, list):
        return []

    out: list[tuple[str, str, dict[str, Any]]] = []
    for peer in data:
        if not isinstance(peer, dict):
            continue
        cost = str(peer.get("cost") or "").strip()
        if cost.lower() == "local":
            continue
        rawIp = str(peer.get("ipv4") or "").strip()
        if not rawIp:
            continue
        ip = rawIp.split("/", 1)[0].strip()
        if not ip:
            continue
        extra: dict[str, Any] = {}
        if cost:
            extra["cost"] = cost
        if peer.get("lat_ms") is not None:
            extra["latMs"] = peer.get("lat_ms")
        out.append((ip, "EasyTier", extra))
    return out


async def _probeDiscoverHost(
    host: str,
    port: int,
    timeout: float,
    *,
    network: str = "LAN",
    extra: dict[str, Any] | None = None,
    socks5Proxy: str = "",
) -> dict[str, Any] | None:
    """Fast raw-socket HTTP/1.1 GET /discover probe (bypasses proxy unless socks5Proxy given)."""
    ep = Endpoint.fromHostPort(host, port)
    try:
        status, body = await _httpRequestAsync(
            ep,
            "GET",
            "/discover",
            headers={"Accept": "application/json"},
            timeout=timeout,
            socks5Proxy=socks5Proxy,
            maxBytes=65536,
        )
    except Exception:
        return None
    if status != 200 or not body:
        return None
    try:
        data = _unwrapEnvelope(json.loads(body.decode("utf-8", errors="ignore")))
    except Exception:
        return None
    if not isinstance(data, dict) or data.get("service") != "ghost-downloader-fnos":
        return None

    rawPlatform = str(data.get("platform") or "fnos").strip().lower()
    platform = rawPlatform if rawPlatform in {"fnos", "docker"} else (rawPlatform or "fnos")
    actualPort = int(port)
    epOut = Endpoint.fromHostPort(host, actualPort)
    result: dict[str, Any] = {
        "host": epOut.host,
        "port": actualPort,
        "url": epOut.baseUrl,
        "hostname": str(data.get("hostname") or epOut.host),
        "version": str(data.get("version") or ""),
        "protocolVersion": int(data.get("protocolVersion") or 1),
        "pairRequired": bool(data.get("pairRequired", True)),
        "platform": platform,
        "serverId": str(data.get("serverId") or "").strip(),
        "network": network,
    }
    if extra:
        for k, v in extra.items():
            if k not in result:
                result[k] = v
    return result


_NETWORK_PRIORITY = {"LAN": 0, "EasyTier": 1, "Tailscale": 2}


async def discoverServers(
    timeout: float = 2.0,
    ports: tuple[int, ...] = (14371, 8080),
    *,
    priorityHost: str = "",
    socks5Proxy: str = "",
) -> list[dict[str, Any]]:
    """Concurrently discover fnOS & Docker NAS nodes across LAN (ARP + fast /24), Tailscale, and EasyTier."""
    tsTask = asyncio.create_task(_discoverTailscaleCandidates())
    etTask = asyncio.create_task(_discoverEasyTierCandidates())
    arpTask = asyncio.create_task(_arpNeighborHosts())
    lanHosts = _localSubnetCandidates(priorityHost=priorityHost)
    tsPeers, etPeers, arpHosts = await asyncio.gather(tsTask, etTask, arpTask, return_exceptions=True)

    overlayTimeout = min(float(timeout), 2.0)
    priorityTimeout = min(float(timeout), 1.5)
    lanBlindTimeout = min(float(timeout), 0.38)

    # (host, port, network, extra, probeTimeout)
    probeSpecs: list[tuple[str, int, str, dict[str, Any], float]] = []
    seenTargets: set[tuple[str, int]] = set()

    def addSpec(host: str, port: int, network: str, extra: dict[str, Any], probeTimeout: float) -> None:
        key = (host, port)
        if host and key not in seenTargets:
            seenTargets.add(key)
            probeSpecs.append((host, port, network, extra, probeTimeout))

    # 1. Configured priority host first
    if priorityHost and priorityHost.strip():
        for p in ports:
            addSpec(priorityHost.strip(), p, "LAN", {}, priorityTimeout)

    # 2. Live ARP neighbors (known active LAN hosts)
    if isinstance(arpHosts, list):
        for host in arpHosts:
            for p in ports:
                addSpec(host, p, "LAN", {}, priorityTimeout)

    # 3. Overlay peers (EasyTier / Tailscale)
    for peerList in (etPeers, tsPeers):
        if isinstance(peerList, list):
            for host, net, extra in peerList:
                for p in ports:
                    addSpec(host, p, net, extra, overlayTimeout)

    # 4. Blind LAN /24 sweep with ultra-fast 0.45s timeout
    for host in lanHosts:
        for p in ports:
            addSpec(host, p, "LAN", {}, lanBlindTimeout)

    if not probeSpecs:
        return []

    sem = asyncio.Semaphore(1024)

    async def scanOne(
        host: str, port: int, net: str, extra: dict[str, Any], probeTimeout: float
    ) -> dict[str, Any] | None:
        async with sem:
            proxy = socks5Proxy if net == "EasyTier" and socks5Proxy else ""
            return await _probeDiscoverHost(host, port, probeTimeout, network=net, extra=extra, socks5Proxy=proxy)

    rawResults = await asyncio.gather(
        *(scanOne(h, p, n, ex, to) for h, p, n, ex, to in probeSpecs),
        return_exceptions=True,
    )

    # Deduplicate by serverId (if present) else (host, port), preferring LAN > EasyTier > Tailscale & 14371 > 8080
    bestByKey: dict[str, dict[str, Any]] = {}

    def rank(item: dict[str, Any]) -> tuple[int, int]:
        netRank = _NETWORK_PRIORITY.get(str(item.get("network") or "LAN"), 9)
        portRank = 0 if item.get("port") == 14371 else 1
        return netRank, portRank

    for item in rawResults:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("serverId") or "").strip()
        dedupKey = f"id:{sid}" if sid else f"hp:{item['host']}:{item['port']}"
        prev = bestByKey.get(dedupKey)
        if prev is None or rank(item) < rank(prev):
            bestByKey[dedupKey] = item

    found = list(bestByKey.values())
    found.sort(key=lambda d: (rank(d), str(d.get("hostname") or d.get("host") or "").lower()))
    return found


# ── Pure-stdlib RFC 6455 asyncio WebSocket client ──


class _WsAuthError(Exception):
    """Raised when Peer Link WebSocket handshake fails with HTTP 401/403."""

    def __init__(self, statusCode: int) -> None:
        super().__init__(f"WebSocket authentication failed (HTTP {statusCode})")
        self.statusCode = statusCode


_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class _SimpleWsClient:
    """Zero-dependency pure-stdlib RFC 6455 asyncio WebSocket client (TLS, IPv6, basePath, SOCKS5)."""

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
        endpoint: Endpoint,
        relPath: str,
        *,
        headers: dict[str, str] | None = None,
        openTimeout: float = 10.0,
        maxSize: int = 4 * 1024 * 1024,
        pingInterval: float = 20.0,
        allowInsecureTls: bool = False,
        socks5Proxy: str = "",
    ) -> _SimpleWsClient:
        reader, writer = await _openStream(
            endpoint.host,
            endpoint.port,
            useTls=endpoint.isTls,
            allowInsecureTls=allowInsecureTls,
            socks5Proxy=socks5Proxy,
            timeout=openTimeout,
        )
        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            reqLines = [
                f"GET {endpoint.httpPath(relPath)} HTTP/1.1",
                f"Host: {endpoint.hostHeader}",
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

            if opcode == 0x8:
                await self.close()
                break
            if opcode == 0x9:
                try:
                    await self._sendFrame(0xA, payload)
                except Exception:
                    break
                continue
            if opcode == 0xA:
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


# ── Local external player detection & launcher ──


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
    ("VLC", ("vlc.exe",), (r"VideoLAN\VLC\vlc.exe",)),
    ("mpv", ("mpv.exe", "mpvnet.exe"), (r"mpv\mpv.exe", r"mpv.net\mpvnet.exe")),
    ("MPC-BE", ("mpc-be64.exe", "mpc-be.exe"), (r"MPC-BE x64\mpc-be64.exe", r"MPC-BE\mpc-be.exe")),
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


# ── Single-server NasClient ──


class NasClient(QObject):
    """Deep module managing one NAS Peer Link connection, state mirror, and RPC."""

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
    _RECONNECT_DELAYS: tuple[int, ...] = (3, 5, 10, 15, 30)

    def __init__(
        self,
        config: FnosConfig,
        runner: CoroutineRunner | None = None,
        parent: QObject | None = None,
        *,
        profile: ServerProfile | None = None,
        onProfileUpdated: Callable[[ServerProfile], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._runner = runner
        self._profile = profile
        self._onProfileUpdated = onProfileUpdated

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
        self._remotePlatform: str = profile.platform if profile is not None else "fnos"
        self._remoteServerId: str = profile.serverId if profile is not None else ""
        self._streamTokenCache: dict[str, tuple[str, float]] = {}

        self._ws: Any = None
        self._wsTask: asyncio.Task | None = None
        self._shouldReconnect = False
        self._connGen = 0
        self._pendingRpcs: dict[str, asyncio.Future[Any]] = {}

    # ── profile & endpoint properties ──

    @property
    def profile(self) -> ServerProfile | None:
        return self._profile

    @property
    def profileId(self) -> str:
        return self._profile.id if self._profile is not None else ""

    @property
    def displayName(self) -> str:
        if self._profile is not None:
            return self._profile.displayName
        return self.hostname or self.host or "NAS"

    @property
    def endpoint(self) -> Endpoint:
        if self._profile is not None:
            return Endpoint.parse(self._profile.url, defaultPort=14371)
        return Endpoint.fromHostPort(
            str(self._config.host.value or "").strip(),
            int(self._config.port.value or 14371),
        )

    @property
    def token(self) -> str:
        if self._profile is not None:
            return str(self._profile.token or "").strip()
        return str(self._config.token.value or "").strip()

    @property
    def allowInsecureTls(self) -> bool:
        return bool(self._profile.allowInsecureTls) if self._profile is not None else False

    @property
    def socks5Proxy(self) -> str:
        return str(self._profile.socks5Proxy or "").strip() if self._profile is not None else ""

    @property
    def lastFolder(self) -> str:
        if self._profile is not None:
            return str(self._profile.lastFolder or "").strip()
        return str(self._config.lastNasFolder.value or "").strip()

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
        return self.endpoint.isValid and bool(self.token)

    @property
    def statusText(self) -> str:
        return self._statusText

    @property
    def hostname(self) -> str:
        if self._profile is not None:
            return self._profile.displayName
        return str(self._config.hostname.value or self._config.host.value or "")

    @property
    def host(self) -> str:
        return self.endpoint.host

    @property
    def port(self) -> int:
        return self.endpoint.port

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

    @property
    def remotePlatform(self) -> str:
        return self._remotePlatform

    @property
    def remoteServerId(self) -> str:
        return self._remoteServerId

    def taskById(self, taskId: str) -> NasTask | None:
        if taskId in self._tasksById:
            return self._tasksById[taskId]
        candidate = makeNasTaskId(taskId, self.profileId) if not taskId.startswith(NAS_TASK_PREFIX) else taskId
        if candidate in self._tasksById:
            return self._tasksById[candidate]
        # Fallback: match by remoteId suffix
        for t in self._tasksById.values():
            if t.remoteId == taskId:
                return t
        return None

    def _notifyProfileUpdated(self) -> None:
        if self._profile is not None and self._onProfileUpdated is not None:
            if self._runner is not None:
                self._runner.post(self._onProfileUpdated, self._profile)
            else:
                self._onProfileUpdated(self._profile)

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

    def _authHeaders(self) -> dict[str, str]:
        tok = self.token
        return {"Authorization": f"Bearer {tok}"} if tok else {}

    # ── Discovery & pairing ──

    async def discoverLan(self, timeout: float = 1.5, port: int | None = None) -> list[dict[str, Any]]:
        """Backward-compatible wrapper around unified multi-network discoverServers()."""
        ports = (int(port),) if port is not None else (14371, 8080)
        return await discoverServers(
            timeout=timeout,
            ports=ports,
            priorityHost=self.host,
            socks5Proxy=self.socks5Proxy,
        )

    async def requestPair(
        self,
        host: str,
        port: int = 14371,
        clientName: str | None = None,
        timeout: float = 65.0,
        *,
        allowInsecureTls: bool | None = None,
        socks5Proxy: str | None = None,
    ) -> dict[str, Any]:
        """Request one-click pairing on NAS WebUI; supports full URL or host+port."""
        ep = Endpoint.parse(host, defaultPort=port) if "://" in host else Endpoint.fromHostPort(host, port)
        useInsecure = self.allowInsecureTls if allowInsecureTls is None else bool(allowInsecureTls)
        useProxy = self.socks5Proxy if socks5Proxy is None else str(socks5Proxy or "").strip()

        payload = json.dumps({
            "clientName": (clientName or socket.gethostname() or "Ghost Downloader PC").strip(),
            "version": _appVersion(),
        }, ensure_ascii=False).encode("utf-8")

        status, raw = await _httpRequestAsync(
            ep,
            "POST",
            "/api/peer/pair",
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            body=payload,
            timeout=timeout,
            allowInsecureTls=useInsecure,
            socks5Proxy=useProxy,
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
        hostname = str(data.get("hostname") or ep.host)
        rawPlatform = str(data.get("platform") or "").strip().lower()
        remoteSid = str(data.get("serverId") or "").strip()
        result = {
            "approved": approved,
            "token": token,
            "hostname": hostname,
            "platform": rawPlatform or self._remotePlatform,
            "serverId": remoteSid,
            "reason": data.get("reason"),
        }
        if approved and token:
            if rawPlatform in {"fnos", "docker"}:
                self._remotePlatform = rawPlatform
            if remoteSid:
                self._remoteServerId = remoteSid
            if self._profile is not None:
                self._profile.url = ep.baseUrl
                self._profile.token = token
                if not self._profile.name.strip():
                    self._profile.name = hostname
                if rawPlatform in {"fnos", "docker"}:
                    self._profile.platform = rawPlatform
                if remoteSid:
                    self._profile.serverId = remoteSid
                self._profile.allowInsecureTls = useInsecure
                self._profile.socks5Proxy = useProxy
                self._notifyProfileUpdated()
            else:
                if self._runner is not None:
                    self._runner.post(
                        self._config.updateConnection,
                        host=ep.host,
                        port=ep.port,
                        token=token,
                        hostname=hostname,
                    )
                else:
                    self._config.updateConnection(
                        host=ep.host,
                        port=ep.port,
                        token=token,
                        hostname=hostname,
                    )
            await self.connect(
                url=ep.baseUrl,
                token=token,
                hostname=hostname,
                allowInsecureTls=useInsecure,
                socks5Proxy=useProxy,
            )
        return result

    # ── WebSocket lifecycle ──

    @staticmethod
    def _formatConnectError(exc: BaseException) -> str:
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
            return "连接超时"
        if isinstance(exc, ConnectionRefusedError):
            return "连接被拒绝"
        if isinstance(exc, ssl.SSLError):
            return "TLS 证书校验失败"
        if isinstance(exc, socket.gaierror):
            return "地址无法解析"
        if isinstance(exc, OSError):
            return "主机不可达"
        msg = str(exc).strip()
        return msg or type(exc).__name__

    async def connect(
        self,
        *,
        url: str | None = None,
        host: str | None = None,
        port: int | None = None,
        token: str | None = None,
        hostname: str | None = None,
        allowInsecureTls: bool | None = None,
        socks5Proxy: str | None = None,
    ) -> None:
        """Start persistent Peer Link WebSocket connection, cancelling any prior attempt immediately."""
        if url is not None:
            ep = Endpoint.parse(url, defaultPort=14371)
        elif host is not None or port is not None:
            ep = Endpoint.fromHostPort(
                host if host is not None else self.host,
                int(port if port is not None else self.port),
            )
        else:
            ep = self.endpoint

        targetToken = (token if token is not None else self.token).strip()
        targetHostname = (hostname if hostname is not None else self.hostname).strip()

        self._connGen += 1
        gen = self._connGen

        if not ep.isValid:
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
            f"正在连接 {ep.hostHeader}...",
            connecting=True,
            reconnecting=False,
        )
        overrideEp = ep if (url is not None or host is not None or port is not None) else None
        self._wsTask = asyncio.get_running_loop().create_task(
            self._wsLoop(
                gen,
                overrideEndpoint=overrideEp,
                overrideToken=targetToken if token is not None else None,
                overrideHostname=targetHostname if hostname is not None else None,
                overrideInsecureTls=allowInsecureTls,
                overrideSocks5Proxy=socks5Proxy,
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
        self._streamTokenCache.clear()
        if clearTasks:
            hadTasks = bool(self._tasksById)
            self._tasksById.clear()
            self._taskOrder.clear()
            self._draftState = {}
            self._remoteSettings = {}
            self._remotePackSettings = {}
            self._runtimes = []
            if self._profile is None:
                self._remotePlatform = "fnos"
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
        overrideEndpoint: Endpoint | None = None,
        overrideToken: str | None = None,
        overrideHostname: str | None = None,
        overrideInsecureTls: bool | None = None,
        overrideSocks5Proxy: str | None = None,
    ) -> None:
        backoffIdx = 0
        attempt = 0

        while self._shouldReconnect and gen == self._connGen:
            ep = overrideEndpoint if overrideEndpoint is not None else self.endpoint
            token = (overrideToken if overrideToken is not None else self.token).strip()
            displayName = (overrideHostname if overrideHostname is not None else self.hostname).strip() or ep.host
            useInsecure = self.allowInsecureTls if overrideInsecureTls is None else bool(overrideInsecureTls)
            useProxy = self.socks5Proxy if overrideSocks5Proxy is None else str(overrideSocks5Proxy or "").strip()

            if not ep.isValid or not token:
                if gen == self._connGen:
                    self._shouldReconnect = False
                    self._setConnectionState(False, "未配置 NAS 连接", connecting=False, reconnecting=False)
                return

            if attempt > 0 and gen == self._connGen:
                self._setConnectionState(
                    False,
                    f"正在重连 {ep.hostHeader}...",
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
                    ep,
                    wsPath,
                    headers={"Authorization": f"Bearer {token}"},
                    openTimeout=10.0,
                    maxSize=4 * 1024 * 1024,
                    pingInterval=20.0,
                    allowInsecureTls=useInsecure,
                    socks5Proxy=useProxy,
                )
                if gen != self._connGen:
                    await ws.close()
                    return
                self._ws = ws
                wasConnected = True
                backoffIdx = 0
                overrideEndpoint = overrideToken = overrideHostname = None
                overrideInsecureTls = overrideSocks5Proxy = None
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
                statusMsg = f"无法连接到 {ep.hostHeader}{reasonText}，{delay}s 后重试"

            self._setConnectionState(False, statusMsg, connecting=False, reconnecting=True)
            try:
                await asyncio.sleep(delay)
            except asyncio.CancelledError:
                break

    async def _safeInitialPull(self) -> None:
        try:
            ep = self.endpoint
            status, body = await _httpRequestAsync(
                ep,
                "GET",
                "/discover",
                headers={"Accept": "application/json"},
                timeout=4.0,
                allowInsecureTls=self.allowInsecureTls,
                socks5Proxy=self.socks5Proxy,
                maxBytes=65536,
            )
            if status == 200 and body:
                disc = _unwrapEnvelope(json.loads(body.decode("utf-8", errors="ignore")))
                if isinstance(disc, dict):
                    changed = False
                    rawPlat = str(disc.get("platform") or "").strip().lower()
                    if rawPlat in {"fnos", "docker"} and rawPlat != self._remotePlatform:
                        self._remotePlatform = rawPlat
                        if self._profile is not None:
                            self._profile.platform = rawPlat
                            changed = True
                    sid = str(disc.get("serverId") or "").strip()
                    if sid and sid != self._remoteServerId:
                        self._remoteServerId = sid
                        if self._profile is not None:
                            self._profile.serverId = sid
                            changed = True
                    if changed:
                        self._notifyProfileUpdated()
        except Exception as exc:
            logger.debug("fnOS initial /discover probe failed: {}", repr(exc))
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
        sid = self.profileId
        sname = self.displayName
        newById: dict[str, NasTask] = {}
        newOrder: list[str] = []

        for entry in items:
            if not isinstance(entry, dict):
                continue
            remoteId = str(entry.get("id") or "")
            if not remoteId:
                continue
            taskId = makeNasTaskId(remoteId, sid)
            existing = self._tasksById.get(taskId)
            if existing is not None:
                existing.nasHost = nasHost
                existing.nasHostname = nasHostname
                existing.serverId = sid
                existing.serverName = sname
                existing.updateFromRemote(entry)
                newById[taskId] = existing
            else:
                newById[taskId] = NasTask.fromRemoteDict(
                    entry, nasHost=nasHost, nasHostname=nasHostname, serverId=sid, serverName=sname
                )
            newOrder.append(taskId)

        self._tasksById = newById
        self._taskOrder = newOrder
        self._emitSignal(self.tasksChanged)

    def _applyTaskProgress(self, progressMap: dict[str, Any]) -> None:
        updated: list[NasTask] = []
        addedNew = False
        nasHost = self.host
        nasHostname = self.hostname
        sid = self.profileId
        sname = self.displayName

        for remoteId, entry in progressMap.items():
            if not isinstance(entry, dict):
                continue
            rid = str(entry.get("id") or remoteId)
            if not rid:
                continue
            taskId = makeNasTaskId(rid, sid)
            task = self._tasksById.get(taskId)
            if task is None:
                task = NasTask.fromRemoteDict(
                    entry, nasHost=nasHost, nasHostname=nasHostname, serverId=sid, serverName=sname
                )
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

    # ── RPC, short-lived stream tokens & HTTP convenience methods ──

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

    async def fetchStreamToken(self, remoteId: str, ttl: int = 7200) -> str | None:
        """Request a short-lived task-scoped HMAC stream token (returns None if unsupported)."""
        rid = str(remoteId or "").strip()
        if not rid:
            return None
        cached = self._streamTokenCache.get(rid)
        if cached is not None and cached[1] > time.time() + 60:
            return cached[0]
        try:
            tok = await self.rpc("createStreamToken", rid, int(ttl))
            if isinstance(tok, str) and tok.strip():
                clean = tok.strip()
                self._streamTokenCache[rid] = (clean, time.time() + max(60, int(ttl) - 60))
                return clean
        except Exception as exc:
            logger.debug("createStreamToken unavailable, falling back to token: {}", repr(exc))
        return None

    def _cachedStreamToken(self, remoteId: str) -> str | None:
        cached = self._streamTokenCache.get(str(remoteId or "").strip())
        if cached is not None and cached[1] > time.time():
            return cached[0]
        return None

    def _authQuery(self, remoteId: str, streamToken: str | None = None) -> str:
        st = (streamToken or "").strip() or (self._cachedStreamToken(remoteId) or "")
        if st:
            return f"?st={urllib.parse.quote(st, safe='')}"
        tok = self.token
        return f"?token={urllib.parse.quote(tok, safe='')}" if tok else ""

    def playerUrl(self, remoteId: str, streamToken: str | None = None) -> str:
        """Build authenticated Peer Link HTML5 player URL (prefers short-lived ?st= token)."""
        rid = urllib.parse.quote(str(remoteId or "").strip(), safe="")
        return f"{self.endpoint.httpUrl(f'/api/tasks/{rid}/player')}{self._authQuery(remoteId, streamToken)}"

    def streamUrl(self, remoteId: str, streamToken: str | None = None) -> str:
        """Build authenticated Peer Link direct Range stream URL (prefers short-lived ?st= token)."""
        rid = urllib.parse.quote(str(remoteId or "").strip(), safe="")
        return f"{self.endpoint.httpUrl(f'/api/tasks/{rid}/stream')}{self._authQuery(remoteId, streamToken)}"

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
        res = await self.rpc("draftPreview", url, "remote")
        return res if isinstance(res, dict) else {"sheets": []}

    async def setDraftOutputFolder(self, folder: str) -> Any:
        res = await self.rpc("setDraftOutputFolder", folder, "remote")
        if folder and folder.strip():
            clean = folder.strip()
            if self._profile is not None:
                self._profile.lastFolder = clean
                self._notifyProfileUpdated()
            else:
                if self._runner is not None:
                    self._runner.post(self._config.setValue, self._config.lastNasFolder, clean)
                else:
                    self._config.setValue(self._config.lastNasFolder, clean)
        return res

    async def setDraftSubworkerCount(self, count: int) -> Any:
        return await self.rpc("setDraftSubworkerCount", int(count), "remote")

    setDraftBlockNum = setDraftSubworkerCount

    async def confirmDraft(self, autoStart: bool = True) -> Any:
        return await self.rpc("confirmDraft", bool(autoStart), "remote")

    async def clearDraft(self) -> Any:
        return await self.rpc("clearDraft", "remote")

    async def fetchRoots(self) -> dict[str, Any]:
        status, raw = await _httpRequestAsync(
            self.endpoint,
            "GET",
            "/api/fs/roots",
            headers=self._authHeaders(),
            timeout=10.0,
            allowInsecureTls=self.allowInsecureTls,
            socks5Proxy=self.socks5Proxy,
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
        relPath = "/api/fs/list" + (f"?{query}" if query else "")
        status, raw = await _httpRequestAsync(
            self.endpoint,
            "GET",
            relPath,
            headers=self._authHeaders(),
            timeout=10.0,
            allowInsecureTls=self.allowInsecureTls,
            socks5Proxy=self.socks5Proxy,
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
            ep = Endpoint.parse(rawUrl)
            relPath = urllib.parse.urlsplit(rawUrl).path or "/"
            if q := urllib.parse.urlsplit(rawUrl).query:
                relPath += f"?{q}"
            epNoBase = Endpoint(scheme=ep.scheme, host=ep.host, port=ep.port, basePath="")
        else:
            epNoBase = self.endpoint
            relPath = "/" + rawUrl.lstrip("./")
        try:
            status, body = await _httpRequestAsync(
                epNoBase,
                "GET",
                relPath,
                headers=self._authHeaders(),
                timeout=timeout,
                allowInsecureTls=self.allowInsecureTls,
                socks5Proxy=self.socks5Proxy,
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
        """Sync safe non-path PC general & pack settings to this connected NAS."""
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


# ── Multi-server NasCluster ──


class NasCluster(QObject):
    """Deep module managing multiple simultaneous NasClient connections and profiles."""

    serversChanged = Signal()
    activeServerChanged = Signal(str)
    connectionChanged = Signal(str, bool, str)
    tasksChanged = Signal()
    taskProgressChanged = Signal(list)
    draftChanged = Signal(str, dict)
    runtimesChanged = Signal(str, list)
    remoteSettingsChanged = Signal(str, dict)
    remotePackSettingsChanged = Signal(str, dict)
    pcSettingsSynced = Signal(str, dict)
    noticeReceived = Signal(str, dict)

    def __init__(
        self,
        config: FnosConfig,
        runner: CoroutineRunner | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._runner = runner
        self._profiles: dict[str, ServerProfile] = {}
        self._order: list[str] = []
        self._clients: dict[str, NasClient] = {}
        self._activeServerId: str = ""

        self._loadInitialServers()

    def _loadInitialServers(self) -> None:
        loaded = self._config.loadServers()
        for profile in loaded:
            self._registerProfile(profile)
        savedActive = str(self._config.activeServerId.value or "").strip()
        if savedActive in self._profiles:
            self._activeServerId = savedActive
        elif self._order:
            self._activeServerId = self._order[0]

    def reloadFromConfig(self) -> None:
        """Reload server profiles from FnosConfig after PackConfig.load() (must run on Qt main thread)."""
        loaded = self._config.loadServers()
        newIds = [p.id for p in loaded]
        newIdSet = set(newIds)

        # Remove stale/placeholder profiles (e.g. early empty srv_default before PackConfig.load)
        for oldId in list(self._order):
            if oldId not in newIdSet:
                self._order.remove(oldId)
                self._profiles.pop(oldId, None)
                oldClient = self._clients.pop(oldId, None)
                if oldClient is not None:
                    oldClient.setParent(None)
                    oldClient.deleteLater()

        # Reconcile loaded profiles in exact saved order without calling _persist()
        self._order = []
        for profile in loaded:
            self._order.append(profile.id)
            existingProfile = self._profiles.get(profile.id)
            existingClient = self._clients.get(profile.id)
            if existingProfile is not None and existingClient is not None:
                for fieldName, val in profile.toDict().items():
                    if fieldName != "id" and hasattr(existingProfile, fieldName):
                        setattr(existingProfile, fieldName, val)
                existingClient._remotePlatform = existingProfile.platform
                existingClient._remoteServerId = existingProfile.serverId
            else:
                self._registerProfile(profile)

        savedActive = str(self._config.activeServerId.value or "").strip()
        if savedActive in self._profiles:
            self._activeServerId = savedActive
        elif self._order:
            self._activeServerId = self._order[0]
        else:
            self._activeServerId = ""

        self.serversChanged.emit()
        if self._activeServerId:
            self.activeServerChanged.emit(self._activeServerId)

    def _registerProfile(self, profile: ServerProfile) -> NasClient:
        self._profiles[profile.id] = profile
        if profile.id not in self._order:
            self._order.append(profile.id)
        client = NasClient(
            self._config,
            runner=self._runner,
            parent=self,
            profile=profile,
            onProfileUpdated=self._onClientProfileUpdated,
        )
        sid = profile.id
        client.connectionChanged.connect(lambda c, s, _id=sid: self.connectionChanged.emit(_id, c, s))
        client.tasksChanged.connect(lambda: self.tasksChanged.emit())
        client.taskProgressChanged.connect(lambda lst: self.taskProgressChanged.emit(lst))
        client.draftChanged.connect(lambda d, _id=sid: self.draftChanged.emit(_id, d))
        client.runtimesChanged.connect(lambda l, _id=sid: self.runtimesChanged.emit(_id, l))
        client.remoteSettingsChanged.connect(lambda d, _id=sid: self.remoteSettingsChanged.emit(_id, d))
        client.remotePackSettingsChanged.connect(lambda d, _id=sid: self.remotePackSettingsChanged.emit(_id, d))
        client.pcSettingsSynced.connect(lambda d, _id=sid: self.pcSettingsSynced.emit(_id, d))
        client.noticeReceived.connect(lambda d, _id=sid: self.noticeReceived.emit(_id, d))
        self._clients[sid] = client
        return client

    def _onClientProfileUpdated(self, _profile: ServerProfile) -> None:
        self._persist()
        self.serversChanged.emit()

    def _persist(self) -> None:
        self._config.saveServers(self.profiles, activeId=self._activeServerId)

    # ── properties ──

    @property
    def profiles(self) -> list[ServerProfile]:
        return [self._profiles[sid] for sid in self._order if sid in self._profiles]

    @property
    def clients(self) -> list[NasClient]:
        return [self._clients[sid] for sid in self._order if sid in self._clients]

    @property
    def activeServerId(self) -> str:
        return self._activeServerId

    @property
    def activeClient(self) -> NasClient:
        if self._activeServerId in self._clients:
            return self._clients[self._activeServerId]
        if self._order:
            self._activeServerId = self._order[0]
            return self._clients[self._activeServerId]
        profile = ServerProfile(id="srv_default", name="")
        client = self._registerProfile(profile)
        self._activeServerId = profile.id
        return client

    @property
    def connectedClients(self) -> list[NasClient]:
        return [c for c in self.clients if c.isConnected]

    @property
    def tasks(self) -> list[NasTask]:
        merged: list[NasTask] = []
        for client in self.clients:
            merged.extend(client.tasks)
        return merged

    @property
    def isMultiServer(self) -> bool:
        return len(self._clients) > 1

    # ── lookups ──

    def clientById(self, serverId: str) -> NasClient | None:
        return self._clients.get(str(serverId or ""))

    def profileById(self, serverId: str) -> ServerProfile | None:
        return self._profiles.get(str(serverId or ""))

    def taskById(self, taskId: str) -> NasTask | None:
        if isinstance(taskId, str) and taskId.startswith(NAS_TASK_PREFIX):
            rest = taskId[len(NAS_TASK_PREFIX):]
            if ":" in rest:
                sid, _ = rest.split(":", 1)
                client = self._clients.get(sid)
                if client is not None:
                    found = client.taskById(taskId)
                    if found is not None:
                        return found
        for client in self.clients:
            found = client.taskById(taskId)
            if found is not None:
                return found
        return None

    # ── CRUD & active selection ──

    def setActiveServer(self, serverId: str) -> NasClient | None:
        if serverId not in self._clients:
            return None
        if serverId != self._activeServerId:
            self._activeServerId = serverId
            self._persist()
            self.activeServerChanged.emit(serverId)
        return self._clients[serverId]

    def addServer(
        self,
        profile: ServerProfile | None = None,
        *,
        select: bool = True,
    ) -> ServerProfile:
        if profile is None:
            profile = ServerProfile(id=f"srv_{uuid4().hex[:8]}", name="")
        elif not profile.id or profile.id in self._profiles:
            profile = ServerProfile.fromDict({**profile.toDict(), "id": f"srv_{uuid4().hex[:8]}"})

        self._registerProfile(profile)
        if select:
            self._activeServerId = profile.id
        self._persist()
        self.serversChanged.emit()
        if select:
            self.activeServerChanged.emit(profile.id)
        return profile

    def updateServer(self, serverId: str, **fields: Any) -> ServerProfile | None:
        profile = self._profiles.get(serverId)
        if profile is None:
            return None
        for key, value in fields.items():
            if hasattr(profile, key) and key != "id":
                setattr(profile, key, value)
        client = self._clients.get(serverId)
        if client is not None and "platform" in fields and fields["platform"] in {"fnos", "docker"}:
            client._remotePlatform = fields["platform"]
        self._persist()
        self.serversChanged.emit()
        return profile

    def removeServer(self, serverId: str) -> bool:
        if len(self._order) <= 1 or serverId not in self._profiles:
            return False
        self._order.remove(serverId)
        self._profiles.pop(serverId, None)
        client = self._clients.pop(serverId, None)
        if client is not None:
            client.runAsync(client.disconnect())
        wasActive = self._activeServerId == serverId
        if wasActive:
            self._activeServerId = self._order[0]
        self._persist()
        self.serversChanged.emit()
        self.tasksChanged.emit()
        if wasActive:
            self.activeServerChanged.emit(self._activeServerId)
        return True

    # ── cluster-wide async actions ──

    async def connectAllAuto(self) -> None:
        coros = [
            client.connect()
            for client in self.clients
            if client.profile is not None and client.profile.autoConnect and client.hasCredentials
        ]
        if coros:
            await asyncio.gather(*coros, return_exceptions=True)

    async def disconnectAll(self) -> None:
        for client in self.clients:
            await client.disconnect()

    async def discoverServers(self, timeout: float = 2.5) -> list[dict[str, Any]]:
        active = self.activeClient
        return await discoverServers(
            timeout=timeout,
            priorityHost=active.host,
            socks5Proxy=active.socks5Proxy,
        )
