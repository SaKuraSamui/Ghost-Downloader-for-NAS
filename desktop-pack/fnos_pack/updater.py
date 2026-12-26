"""Self-update engine for fnos_pack desktop FeaturePack (100% pure stdlib, strict TLS & SHA-256).

Stages verified updates into ``FEATURES_DIR / "fnos_pack_pending"`` so Ghost Downloader 3's
native ``installPendingPacks()`` applies the update atomically on next launch.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shutil
import ssl
import threading
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import IntEnum, auto
from pathlib import Path
from typing import TYPE_CHECKING, Any

from loguru import logger
from PySide6.QtCore import QObject, Signal

if TYPE_CHECKING:
    from .pack import FnosPack

REPO_OWNER = "SaKuraSamui"
REPO_NAME = "Ghost-Downloader-for-NAS"
REPO_WEB_URL = f"https://github.com/{REPO_OWNER}/{REPO_NAME}"
VERSIONS_URLS: tuple[str, ...] = (
    f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/main/versions.json",
)
LATEST_RELEASE_API_URL = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/latest"
TAG_RELEASE_API_URL = f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/releases/tags/v{{version}}"
DOWNLOAD_BASE_URL = f"{REPO_WEB_URL}/releases/download/v{{version}}/{{file}}"

_VERSION_NUM_RE = re.compile(r"\d+")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_USER_AGENT = "GhostDownloader-fnos-pack-updater/4.7"


class PackUpdateState(IntEnum):
    IDLE = auto()
    CHECKING = auto()
    AVAILABLE = auto()
    DOWNLOADING = auto()
    READY = auto()
    FAILED = auto()


@dataclass(frozen=True)
class PackUpdateInfo:
    state: PackUpdateState = PackUpdateState.IDLE
    currentVersion: str = ""
    latestVersion: str = ""
    progress: float = 0.0
    error: str = ""
    releaseUrl: str = ""
    downloadUrl: str = ""
    sha256: str = ""
    size: int = 0


def parseVersion(version: str) -> tuple[int, ...]:
    """Parse dotted numeric version strings such as '4.7.1.1' or 'v4.7.1'."""
    raw = str(version or "").strip().lstrip("vV")
    nums = [int(n) for n in _VERSION_NUM_RE.findall(raw)]
    return tuple(nums) if nums else (0,)


def isNewer(current: str, candidate: str) -> bool:
    """Return True if candidate version is strictly newer than current version."""
    a = list(parseVersion(current))
    b = list(parseVersion(candidate))
    maxLen = max(len(a), len(b))
    a.extend([0] * (maxLen - len(a)))
    b.extend([0] * (maxLen - len(b)))
    return tuple(b) > tuple(a)


def _normalizeSha256(raw: str) -> str:
    cleaned = str(raw or "").strip().lower()
    if cleaned.startswith("sha256:"):
        cleaned = cleaned[len("sha256:"):].strip()
    return cleaned if _SHA256_HEX_RE.match(cleaned) else ""


def _strictSslContext() -> ssl.SSLContext:
    """Build strict TLS verification context (never disables certificate checks)."""
    cafile = None
    try:
        import certifi
        cafile = certifi.where()
    except Exception:
        cafile = None
    ctx = ssl.create_default_context(cafile=cafile)
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def _httpGetJsonSync(url: str, *, timeout: float = 15.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": _USER_AGENT,
        },
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout, context=_strictSslContext()) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}")
        raw = resp.read(2 * 1024 * 1024)
    data = json.loads(raw.decode("utf-8", errors="ignore"))
    if not isinstance(data, dict):
        raise ValueError("响应格式无效")
    return data


def _sha256File(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest().lower()


def _validateZipMember(member: zipfile.ZipInfo) -> str:
    name = member.filename.replace("\\", "/")
    if not name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise ValueError(f"压缩包包含非法路径: {member.filename}")
    parts = [p for p in name.split("/") if p]
    if any(p == ".." for p in parts):
        raise ValueError(f"压缩包包含越界路径: {member.filename}")
    mode = (member.external_attr >> 16) & 0o170000
    if mode == 0o120000:
        raise ValueError(f"压缩包包含不安全的符号链接: {member.filename}")
    return name


def safeExtractPackZip(zipPath: Path, targetPendingDir: Path) -> None:
    """Safely validate and atomically extract fnos_pack.zip into fnos_pack_pending."""
    stagingTmp = targetPendingDir.with_name(f"{targetPendingDir.name}.tmp")
    if stagingTmp.exists():
        shutil.rmtree(stagingTmp, ignore_errors=True)
    stagingTmp.mkdir(parents=True, exist_ok=True)
    rootResolved = stagingTmp.resolve()

    try:
        with zipfile.ZipFile(zipPath, "r") as zf:
            members = zf.infolist()
            if not members:
                raise ValueError("更新包为空")
            for member in members:
                normName = _validateZipMember(member)
                dest = (stagingTmp / normName).resolve()
                if not dest.is_relative_to(rootResolved):
                    raise ValueError(f"压缩包路径逃逸: {member.filename}")
                if member.is_dir() or normName.endswith("/"):
                    dest.mkdir(parents=True, exist_ok=True)
                else:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member, "r") as src, dest.open("wb") as dst:
                        shutil.copyfileobj(src, dst, length=65536)

        if not (stagingTmp / "manifest.toml").is_file() or not (stagingTmp / "pack.py").is_file():
            raise ValueError("更新包缺少 manifest.toml 或 pack.py")

        if targetPendingDir.exists():
            shutil.rmtree(targetPendingDir)
        stagingTmp.rename(targetPendingDir)
    except Exception:
        shutil.rmtree(stagingTmp, ignore_errors=True)
        raise


def _hostGdVersion() -> str:
    try:
        from app.config.constants import VERSION
        return str(VERSION)
    except Exception:
        return "4.7.0"


def _defaultAppDataDir() -> Path:
    try:
        from app.config.paths import APP_DATA_DIR
        return Path(APP_DATA_DIR)
    except Exception:
        return Path.home() / ".ghost_downloader"


def _defaultFeaturesDir() -> Path:
    try:
        from app.config.paths import FEATURES_DIR
        return Path(FEATURES_DIR)
    except Exception:
        return _defaultAppDataDir() / "features"


class PackUpdateService(QObject):
    """Checks, verifies, and stages fnos_pack updates for GD3's native pending installer."""

    changed = Signal(object)

    def __init__(
        self,
        pack: FnosPack,
        *,
        appDataDir: Path | None = None,
        featuresDir: Path | None = None,
        versionsUrls: tuple[str, ...] = VERSIONS_URLS,
        latestReleaseApiUrl: str = LATEST_RELEASE_API_URL,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._pack = pack
        self._appDataDir = appDataDir
        self._featuresDir = featuresDir
        self._versionsUrls = versionsUrls
        self._latestReleaseApiUrl = latestReleaseApiUrl
        self._cancelEvent = threading.Event()
        self._activeWorkId: str | None = None
        self._activeTask: asyncio.Task | None = None
        self._releaseNotesCache: dict[str, dict[str, Any]] = {}
        self._info = PackUpdateInfo(
            state=PackUpdateState.IDLE,
            currentVersion=self.currentVersion,
            releaseUrl=f"{REPO_WEB_URL}/releases",
        )

    @property
    def info(self) -> PackUpdateInfo:
        return self._info

    @property
    def currentVersion(self) -> str:
        manifest = getattr(self._pack, "manifest", None)
        ver = str(getattr(manifest, "version", "") or "").strip()
        return ver or "4.7.1.1"

    @property
    def stagingDir(self) -> Path:
        base = self._appDataDir if self._appDataDir is not None else _defaultAppDataDir()
        return base / "update_staging"

    @property
    def pendingPackDir(self) -> Path:
        base = self._featuresDir if self._featuresDir is not None else _defaultFeaturesDir()
        return base / "fnos_pack_pending"

    def _runner(self):
        services = getattr(self._pack, "services", None)
        return services.coroutineRunner if services is not None else None

    def _emitInfo(self, info: PackUpdateInfo) -> None:
        self._info = info
        runner = self._runner()
        if runner is not None:
            runner.post(self.changed.emit, info)
        else:
            self.changed.emit(info)

    def _submit(self, coro) -> str | asyncio.Task:
        runner = self._runner()
        if runner is not None:
            workId = runner.submit(coro)
            self._activeWorkId = workId
            return workId
        task = asyncio.ensure_future(coro)
        self._activeTask = task
        return task

    def cancel(self) -> None:
        """Cancel any in-flight check or download cleanly."""
        self._cancelEvent.set()
        runner = self._runner()
        if runner is not None and self._activeWorkId is not None:
            runner.cancel(self._activeWorkId)
            self._activeWorkId = None
        if self._activeTask is not None and not self._activeTask.done():
            self._activeTask.cancel()
        self._activeTask = None

    def check(self) -> str | asyncio.Task | None:
        """Asynchronously check for a newer fnos_pack release."""
        if self._info.state in (PackUpdateState.CHECKING, PackUpdateState.DOWNLOADING):
            return None
        self._cancelEvent.clear()
        return self._submit(self._checkAsync())

    def download(self) -> str | asyncio.Task | None:
        """Asynchronously download, verify SHA-256, and stage fnos_pack_pending."""
        if self._info.state not in (PackUpdateState.AVAILABLE, PackUpdateState.FAILED):
            return None
        if not self._info.downloadUrl:
            self._emitInfo(replace(self._info, state=PackUpdateState.FAILED, error="缺少更新下载地址"))
            return None
        self._cancelEvent.clear()
        return self._submit(self._downloadAsync())

    async def releaseNotes(self, version: str = "") -> dict[str, Any]:
        """Fetch and cache release notes for the given (or latest) version."""
        ver = str(version or self._info.latestVersion or self.currentVersion).strip().lstrip("vV")
        if ver in self._releaseNotesCache:
            return dict(self._releaseNotesCache[ver])

        fallbackUrl = f"{REPO_WEB_URL}/releases/tag/v{ver}" if ver else f"{REPO_WEB_URL}/releases"
        apiUrl = TAG_RELEASE_API_URL.format(version=ver) if ver else self._latestReleaseApiUrl
        try:
            data = await asyncio.to_thread(_httpGetJsonSync, apiUrl, timeout=15.0)
            result = {
                "version": str(data.get("tag_name") or ver).lstrip("vV"),
                "publishedAt": str(data.get("published_at") or ""),
                "body": str(data.get("body") or ""),
                "releaseUrl": str(data.get("html_url") or fallbackUrl),
                "prerelease": bool(data.get("prerelease", False)),
            }
            self._releaseNotesCache[ver] = result
            return dict(result)
        except Exception as exc:
            logger.debug("获取 fnos_pack 更新说明失败: {}", repr(exc))
            return {
                "version": ver,
                "publishedAt": "",
                "body": "",
                "releaseUrl": self._info.releaseUrl or fallbackUrl,
                "prerelease": False,
            }

    # ── Private async implementation ──

    async def _checkAsync(self) -> None:
        curVer = self.currentVersion
        self._emitInfo(
            PackUpdateInfo(
                state=PackUpdateState.CHECKING,
                currentVersion=curVer,
                latestVersion=self._info.latestVersion,
                releaseUrl=self._info.releaseUrl or f"{REPO_WEB_URL}/releases",
            )
        )

        meta = await self._fetchRemotePackMeta()
        if self._cancelEvent.is_set():
            return
        if meta is None:
            self._emitInfo(
                PackUpdateInfo(
                    state=PackUpdateState.IDLE,
                    currentVersion=curVer,
                    error="无法获取更新信息，请稍后重试",
                    releaseUrl=f"{REPO_WEB_URL}/releases",
                )
            )
            return

        latestVer = meta["version"]
        gdMin = meta.get("gdMinVersion", "")
        if gdMin and isNewer(_hostGdVersion(), gdMin):
            logger.info("跳过 fnos_pack {} 更新，需要 Ghost Downloader >= {}", latestVer, gdMin)
            self._emitInfo(
                PackUpdateInfo(
                    state=PackUpdateState.IDLE,
                    currentVersion=curVer,
                    latestVersion=latestVer,
                    releaseUrl=meta["releaseUrl"],
                )
            )
            return

        if not latestVer or not isNewer(curVer, latestVer):
            self._emitInfo(
                PackUpdateInfo(
                    state=PackUpdateState.IDLE,
                    currentVersion=curVer,
                    latestVersion=latestVer or curVer,
                    releaseUrl=meta["releaseUrl"],
                )
            )
            return

        # If matching pending directory is already staged, report READY directly
        if self._isPendingVersionReady(latestVer):
            self._emitInfo(
                PackUpdateInfo(
                    state=PackUpdateState.READY,
                    currentVersion=curVer,
                    latestVersion=latestVer,
                    progress=100.0,
                    releaseUrl=meta["releaseUrl"],
                    downloadUrl=meta["downloadUrl"],
                    sha256=meta["sha256"],
                    size=meta["size"],
                )
            )
            return

        self._emitInfo(
            PackUpdateInfo(
                state=PackUpdateState.AVAILABLE,
                currentVersion=curVer,
                latestVersion=latestVer,
                progress=0.0,
                releaseUrl=meta["releaseUrl"],
                downloadUrl=meta["downloadUrl"],
                sha256=meta["sha256"],
                size=meta["size"],
            )
        )

    def _isPendingVersionReady(self, expectedVersion: str) -> bool:
        pending = self.pendingPackDir
        manifestPath = pending / "manifest.toml"
        if not manifestPath.is_file() or not (pending / "pack.py").is_file():
            return False
        try:
            import tomllib
            raw = tomllib.loads(manifestPath.read_text(encoding="utf-8"))
            stagedVer = str(raw.get("pack", {}).get("version") or "").strip()
            return bool(stagedVer) and parseVersion(stagedVer) == parseVersion(expectedVersion)
        except Exception:
            return False

    async def _fetchRemotePackMeta(self) -> dict[str, Any] | None:
        # Primary: versions.json
        for url in self._versionsUrls:
            try:
                data = await asyncio.to_thread(_httpGetJsonSync, url, timeout=15.0)
                packs = data.get("packs")
                packEntry = packs.get("fnos_pack") if isinstance(packs, dict) else None
                if isinstance(packEntry, dict) and packEntry.get("version"):
                    ver = str(packEntry["version"]).strip().lstrip("vV")
                    fileName = str(packEntry.get("file") or "fnos_pack.zip").strip()
                    dlUrl = str(packEntry.get("url") or "").strip() or DOWNLOAD_BASE_URL.format(
                        version=ver, file=fileName
                    )
                    relUrl = str(packEntry.get("releaseUrl") or f"{REPO_WEB_URL}/releases/tag/v{ver}").strip()
                    return {
                        "version": ver,
                        "sha256": _normalizeSha256(str(packEntry.get("sha256") or "")),
                        "size": int(packEntry.get("size") or 0),
                        "gdMinVersion": str(packEntry.get("gdMinVersion") or "").strip(),
                        "downloadUrl": dlUrl,
                        "releaseUrl": relUrl,
                    }
            except Exception as exc:
                logger.debug("读取 versions.json 失败 ({}): {}", url, repr(exc))

        # Fallback: GitHub Releases API /releases/latest
        try:
            rel = await asyncio.to_thread(_httpGetJsonSync, self._latestReleaseApiUrl, timeout=15.0)
            ver = str(rel.get("tag_name") or "").strip().lstrip("vV")
            relUrl = str(rel.get("html_url") or f"{REPO_WEB_URL}/releases").strip()
            assets = rel.get("assets") or []
            asset = next(
                (a for a in assets if isinstance(a, dict) and str(a.get("name") or "") == "fnos_pack.zip"),
                None,
            )
            if ver and isinstance(asset, dict) and asset.get("browser_download_url"):
                return {
                    "version": ver,
                    "sha256": _normalizeSha256(str(asset.get("digest") or "")),
                    "size": int(asset.get("size") or 0),
                    "gdMinVersion": "",
                    "downloadUrl": str(asset["browser_download_url"]),
                    "releaseUrl": relUrl,
                }
        except Exception as exc:
            logger.debug("回退 GitHub Releases API 检查失败: {}", repr(exc))
        return None

    async def _downloadAsync(self) -> None:
        info = self._info
        self._emitInfo(replace(info, state=PackUpdateState.DOWNLOADING, progress=0.0, error=""))

        expectedSha = _normalizeSha256(info.sha256)
        if not expectedSha:
            self._emitInfo(
                replace(
                    info,
                    state=PackUpdateState.FAILED,
                    progress=0.0,
                    error="更新元数据缺少 SHA-256 校验值，已取消下载",
                )
            )
            return

        staging = self.stagingDir
        staging.mkdir(parents=True, exist_ok=True)
        partPath = staging / "fnos_pack.zip.part"
        zipPath = staging / "fnos_pack.zip"
        lastEmitTime = 0.0
        lastPct = -1.0

        def reportProgress(pct: float) -> None:
            nonlocal lastEmitTime, lastPct
            now = time.monotonic()
            clamped = max(0.0, min(99.0, pct))
            if clamped - lastPct >= 1.0 or (now - lastEmitTime) >= 0.15:
                lastEmitTime = now
                lastPct = clamped
                self._emitInfo(replace(self._info, state=PackUpdateState.DOWNLOADING, progress=clamped, error=""))

        try:
            await asyncio.to_thread(
                self._streamDownloadSync,
                info.downloadUrl,
                partPath,
                info.size,
                reportProgress,
            )
            if self._cancelEvent.is_set():
                partPath.unlink(missing_ok=True)
                return

            actualSha = await asyncio.to_thread(_sha256File, partPath)
            if actualSha != expectedSha:
                partPath.unlink(missing_ok=True)
                raise ValueError("更新包 SHA-256 校验不匹配，已删除文件")

            partPath.replace(zipPath)
            await asyncio.to_thread(safeExtractPackZip, zipPath, self.pendingPackDir)
            self._emitInfo(replace(self._info, state=PackUpdateState.READY, progress=100.0, error=""))
        except asyncio.CancelledError:
            partPath.unlink(missing_ok=True)
            raise
        except Exception as exc:
            partPath.unlink(missing_ok=True)
            logger.opt(exception=exc).warning("fnos_pack 更新下载或校验失败")
            self._emitInfo(
                replace(
                    self._info,
                    state=PackUpdateState.FAILED,
                    error=str(exc) or "更新下载失败",
                )
            )

    def _streamDownloadSync(
        self,
        url: str,
        destPath: Path,
        expectedSize: int,
        onProgress: Callable[[float], None],
    ) -> None:
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT}, method="GET")
        with urllib.request.urlopen(req, timeout=30.0, context=_strictSslContext()) as resp:
            if resp.status != 200:
                raise RuntimeError(f"下载更新失败 (HTTP {resp.status})")
            headerLen = resp.headers.get("Content-Length")
            total = int(headerLen) if headerLen and headerLen.isdigit() else expectedSize
            received = 0
            with destPath.open("wb") as f:
                while not self._cancelEvent.is_set():
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    received += len(chunk)
                    if total > 0:
                        onProgress(received / total * 100.0)
