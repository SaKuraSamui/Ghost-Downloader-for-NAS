"""Unified platform abstraction layer for fnOS native (.fpk) and Docker NAS modes."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import secrets
import time
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

PlatformName = Literal["fnos", "docker"]
UiMode = Literal["iframe", "standalone"]

SESSION_COOKIE_NAME = "gd_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600
DEFAULT_STREAM_TOKEN_TTL = 7200
_CGNAT_NET = ipaddress.ip_network("100.64.0.0/10")


def parseRootList(raw: str) -> tuple[Path, ...]:
    """Parse comma- or os.pathsep-separated directory paths without splitting Windows drive letters."""
    items: list[Path] = []
    for chunk in raw.split(","):
        for part in chunk.split(os.pathsep):
            cleaned = part.strip()
            if cleaned:
                items.append(Path(cleaned))
    return tuple(dict.fromkeys(items))


def detectPlatform(
    env: Mapping[str, str] | None = None,
    *,
    hasDockerEnv: bool | None = None,
) -> PlatformName:
    """Detect whether we are running under fnOS native (.fpk) or Docker NAS."""
    e = os.environ if env is None else env
    explicit = (e.get("GD_PLATFORM") or "").strip().lower()
    if explicit in ("fnos", "docker"):
        return explicit  # type: ignore[return-value]
    if e.get("TRIM_PKGVAR") or e.get("TRIM_APPDEST"):
        return "fnos"
    inDocker = Path("/.dockerenv").exists() if hasDockerEnv is None else hasDockerEnv
    if inDocker:
        return "docker"
    if e.get("GD_UNIX_SOCKET"):
        return "fnos"
    if any(e.get(k) for k in ("GD_DOWNLOAD_ROOTS", "GD_WEB_PORT", "GD_PASSWORD")):
        return "docker"
    return "fnos"


@dataclass(frozen=True)
class PlatformEnv:
    platform: PlatformName
    uiMode: UiMode
    dataDir: Path
    webHost: str
    webPort: int
    authEnabled: bool
    username: str
    password: str
    downloadRoots: tuple[Path, ...]
    bundledRuntimesDir: Path | None = None


def _defaultDataDir(platform: PlatformName, e: Mapping[str, str]) -> Path:
    if platform == "fnos":
        raw = e.get("TRIM_PKGVAR") or e.get("GD_DATA_DIR")
        return Path(raw) if raw else (Path(__file__).resolve().parents[1] / ".dev_data")
    raw = e.get("GD_DATA_DIR")
    return Path(raw) if raw else Path("/config")


def _defaultDownloadRoots(platform: PlatformName, e: Mapping[str, str], dataDir: Path) -> tuple[Path, ...]:
    if platform == "docker":
        roots = parseRootList(e.get("GD_DOWNLOAD_ROOTS", ""))
        if roots:
            return roots
        if e.get("GD_DOWNLOAD_DIR"):
            return (Path(e["GD_DOWNLOAD_DIR"]),)
        return (Path("/downloads"),)
    # fnOS mode
    raws = [e.get("TRIM_DATA_SHARE_PATHS", ""), e.get("GD_SHARE_PATHS", ""), e.get("TRIM_DATA_ACCESSIBLE_PATHS", "")]
    roots = tuple(dict.fromkeys(p for r in raws for p in parseRootList(r)))
    if roots:
        return roots
    if e.get("GD_DOWNLOAD_DIR"):
        return (Path(e["GD_DOWNLOAD_DIR"]),)
    return (dataDir / "downloads",)


def getPlatformEnv(
    env: Mapping[str, str] | None = None,
    *,
    hasDockerEnv: bool | None = None,
) -> PlatformEnv:
    e = os.environ if env is None else env
    platform = detectPlatform(e, hasDockerEnv=hasDockerEnv)
    uiMode: UiMode = "iframe" if platform == "fnos" else "standalone"
    dataDir = _defaultDataDir(platform, e)
    webHost = (e.get("GD_HOST") or ("0.0.0.0" if platform == "docker" else "127.0.0.1")).strip()
    rawPort = (e.get("GD_WEB_PORT") or e.get("GD_PORT") or ("8080" if platform == "docker" else "14380")).strip()
    try:
        webPort = int(rawPort)
    except ValueError:
        webPort = 8080 if platform == "docker" else 14380
    username = (e.get("GD_USERNAME") or "admin").strip() or "admin"
    password = e.get("GD_PASSWORD") or ""
    authEnabled = bool(password) if platform == "docker" else True
    downloadRoots = _defaultDownloadRoots(platform, e, dataDir)
    bundledRaw = (e.get("GD_BUNDLED_RUNTIMES_DIR") or "").strip()
    bundledDir = Path(bundledRaw) if bundledRaw else None
    return PlatformEnv(
        platform=platform,
        uiMode=uiMode,
        dataDir=dataDir,
        webHost=webHost,
        webPort=webPort,
        authEnabled=authEnabled,
        username=username,
        password=password,
        downloadRoots=downloadRoots,
        bundledRuntimesDir=bundledDir,
    )


class SessionAuth:
    """Stateless HMAC-signed HttpOnly cookie session manager for Docker standalone auth."""

    def __init__(self, username: str, password: str, *, secret: bytes | None = None, ttl: int = SESSION_TTL_SECONDS) -> None:
        self._username = username
        self._password = password
        self._secret = secret or secrets.token_bytes(32)
        self._ttl = ttl

    @property
    def enabled(self) -> bool:
        return bool(self._password)

    @property
    def username(self) -> str:
        return self._username

    def verifyCredentials(self, username: str, password: str) -> bool:
        if not self.enabled:
            return True
        return hmac.compare_digest(username, self._username) and hmac.compare_digest(password, self._password)

    def _sign(self, exp: int) -> str:
        msg = f"{self._username}:{exp}".encode("utf-8")
        return hmac.new(self._secret, msg, hashlib.sha256).hexdigest()

    def issueToken(self, *, now: float | None = None) -> str:
        exp = int((time.time() if now is None else now) + self._ttl)
        return f"{exp}.{self._sign(exp)}"

    def verifyToken(self, token: str, *, now: float | None = None) -> bool:
        if not self.enabled:
            return True
        if not token or "." not in token:
            return False
        expStr, sig = token.split(".", 1)
        if not expStr.isdigit():
            return False
        exp = int(expStr)
        if exp < int(time.time() if now is None else now):
            return False
        expected = self._sign(exp)
        return hmac.compare_digest(sig, expected)


def signStreamToken(secret: str, taskId: str, *, ttl: int = DEFAULT_STREAM_TOKEN_TTL, now: float | None = None) -> str:
    """Issue a short-lived HMAC token scoped to a single taskId for media streaming."""
    if not secret or not taskId:
        raise ValueError("secret and taskId are required")
    clampedTtl = max(60, min(int(ttl), 86400))
    exp = int((time.time() if now is None else now) + clampedTtl)
    msg = f"stream:{taskId}:{exp}".encode("utf-8")
    sig = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verifyStreamToken(secret: str, taskId: str, token: str, *, now: float | None = None) -> bool:
    """Verify a single-task short-lived stream token."""
    if not secret or not taskId or not token or "." not in token:
        return False
    expStr, sig = token.split(".", 1)
    if not expStr.isdigit():
        return False
    exp = int(expStr)
    if exp < int(time.time() if now is None else now):
        return False
    msg = f"stream:{taskId}:{exp}".encode("utf-8")
    expected = hmac.new(secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def extractClientIp(remote: str | None, xForwardedFor: str | None = None) -> str:
    """Resolve client IP, honoring the first hop of X-Forwarded-For when present."""
    if xForwardedFor:
        first = xForwardedFor.split(",")[0].strip()
        if first:
            return first
    return (remote or "").strip()


def isPrivateIp(rawIp: str) -> bool:
    """Return True for loopback, RFC1918/ULA private, link-local, and Tailscale CGNAT (100.64.0.0/10) IPs."""
    cleaned = (rawIp or "").strip()
    if cleaned.startswith("[") and "]" in cleaned:
        cleaned = cleaned[1:cleaned.index("]")]
    elif cleaned.count(":") == 1:
        cleaned = cleaned.split(":", 1)[0]
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NET:
        return True
    return ip.is_private or ip.is_loopback or ip.is_link_local


class SlidingWindowLimiter:
    """In-memory per-IP sliding window rate limiter with optional lockout duration."""

    _MAX_TRACKED_KEYS = 1024

    def __init__(self, maxAttempts: int, windowSeconds: float, lockSeconds: float = 0.0) -> None:
        self._max = maxAttempts
        self._window = windowSeconds
        self._lock = lockSeconds
        self._hits: dict[str, deque[float]] = {}
        self._lockedUntil: dict[str, float] = {}

    def _sweep(self, now: float) -> None:
        cutoff = now - self._window
        for k in list(self._hits):
            dq = self._hits[k]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                del self._hits[k]
        for k in list(self._lockedUntil):
            if self._lockedUntil[k] <= now:
                del self._lockedUntil[k]

    def _prune(self, key: str, now: float) -> deque[float]:
        if len(self._hits) > self._MAX_TRACKED_KEYS:
            self._sweep(now)
        dq = self._hits.get(key)
        if dq is None:
            return deque()
        cutoff = now - self._window
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if not dq:
            self._hits.pop(key, None)
        return dq

    def isBlocked(self, key: str, *, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        until = self._lockedUntil.get(key, 0.0)
        if until > t:
            return True
        if until:
            self._lockedUntil.pop(key, None)
        return False

    def recordFailure(self, key: str, *, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        if self.isBlocked(key, now=t):
            return True
        dq = self._prune(key, t)
        dq.append(t)
        if len(dq) >= self._max:
            if self._lock > 0:
                self._lockedUntil[key] = t + self._lock
            self._hits.pop(key, None)
            return True
        self._hits[key] = dq
        return False

    def allow(self, key: str, *, now: float | None = None) -> bool:
        t = time.monotonic() if now is None else now
        if self.isBlocked(key, now=t):
            return False
        dq = self._prune(key, t)
        if len(dq) >= self._max:
            return False
        dq.append(t)
        self._hits[key] = dq
        return True

    def reset(self, key: str) -> None:
        self._hits.pop(key, None)
        self._lockedUntil.pop(key, None)
