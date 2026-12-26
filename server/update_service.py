"""Self-update engine for Ghost Downloader NAS (fnOS atomic updater + Docker upgrade guidance)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import signal
import shutil
import ssl
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from enum import IntEnum, auto
from pathlib import Path
from typing import Any

import certifi
from loguru import logger

from app.config.constants import VERSION
from app.models.task import TaskError, toTaskError
from app.signal import Signal

NAS_REPO = "SaKuraSamui/Ghost-Downloader-for-NAS"
NAS_APP_VERSION = os.environ.get("GD_APP_VERSION", "").strip() or "4.7.1.1"
VERSIONS_JSON_URL = f"https://raw.githubusercontent.com/{NAS_REPO}/main/versions.json"
RELEASES_API_BASE = f"https://api.github.com/repos/{NAS_REPO}/releases"
RELEASES_PAGE_URL = f"https://github.com/{NAS_REPO}/releases"
DOCKER_UPGRADE_CMD = "docker compose pull && docker compose up -d"
_USER_AGENT = f"GhostDownloader-NAS/{VERSION}"


def parseVersion(raw: str) -> tuple[int, ...]:
    """Parse dotted numeric version strings (e.g. 'v4.7.1.1') into comparable int tuples."""
    segments: list[int] = []
    acc, hasDigit = 0, False
    for ch in (raw or "").strip().lstrip("vV"):
        if ch.isdigit():
            acc = acc * 10 + int(ch)
            hasDigit = True
        elif ch == "." and hasDigit:
            segments.append(acc)
            acc, hasDigit = 0, False
        else:
            break
    if hasDigit:
        segments.append(acc)
    while segments and segments[-1] == 0:
        segments.pop()
    return tuple(segments)


def isNewer(current: str, latest: str) -> bool:
    return parseVersion(latest) > parseVersion(current)


def _normalizeSha256(raw: str) -> str:
    val = (raw or "").strip().lower()
    if val.startswith("sha256:"):
        val = val[7:].strip()
    return val


def _strictSslContext() -> ssl.SSLContext:
    """Always enforce strict TLS certificate verification using certifi CA bundle."""
    ctx = ssl.create_default_context(cafile=certifi.where())
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def _isSafeRelativeMember(name: str, targetRoot: Path) -> Path:
    normalized = name.replace("\\", "/")
    if not normalized or normalized.startswith("/") or normalized.startswith("\\"):
        raise TaskError("压缩包包含绝对路径: {path}", path=name)
    parts = Path(normalized).parts
    if any(p in ("..", "") for p in parts):
        raise TaskError("压缩包包含非法相对路径: {path}", path=name)
    if len(parts) > 0 and ":" in parts[0]:
        raise TaskError("压缩包包含非法驱动器路径: {path}", path=name)
    resolved = (targetRoot / normalized).resolve()
    if resolved != targetRoot and targetRoot not in resolved.parents:
        raise TaskError("压缩包路径逃逸目标目录: {path}", path=name)
    return resolved


def safeExtractArchive(archivePath: Path, targetDir: Path) -> None:
    """Safely extract zip / tar.gz / tar.xz / fpk archive, blocking traversal and symlinks."""
    if targetDir.exists():
        shutil.rmtree(targetDir)
    targetDir.mkdir(parents=True, exist_ok=True)
    safeRoot = targetDir.resolve()
    lower = archivePath.name.lower()

    if lower.endswith(".zip"):
        with zipfile.ZipFile(archivePath, "r") as zf:
            for info in zf.infolist():
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise TaskError("压缩包包含不允许的符号链接: {path}", path=info.filename)
                if info.is_dir():
                    dest = _isSafeRelativeMember(info.filename.rstrip("/"), safeRoot)
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest = _isSafeRelativeMember(info.filename, safeRoot)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        return

    if lower.endswith((".tar.gz", ".tgz", ".tar.xz", ".tar", ".fpk")):
        with tarfile.open(archivePath, "r:*") as tf:
            for member in tf.getmembers():
                if member.issym() or member.islnk():
                    raise TaskError("压缩包包含不允许的链接文件: {path}", path=member.name)
                if not (member.isfile() or member.isdir()):
                    raise TaskError("压缩包包含不支持的特殊文件: {path}", path=member.name)
                cleaned = member.name
                while cleaned.startswith("./"):
                    cleaned = cleaned[2:]
                if not cleaned or cleaned == ".":
                    continue
                dest = _isSafeRelativeMember(cleaned, safeRoot)
                if member.isdir():
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                extracted = tf.extractfile(member)
                if extracted is None:
                    continue
                with extracted as src, open(dest, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                if member.mode & 0o111:
                    try:
                        dest.chmod(member.mode & 0o777)
                    except OSError:
                        pass
        # If an .fpk outer tar contained app.tgz, unpack app.tgz into targetDir
        innerAppTgz = safeRoot / "app.tgz"
        if lower.endswith(".fpk") and innerAppTgz.is_file():
            innerDir = targetDir.with_name(f"{targetDir.name}_inner")
            safeExtractArchive(innerAppTgz, innerDir)
            shutil.rmtree(targetDir)
            innerDir.rename(targetDir)
        return

    raise TaskError("不支持的更新包格式: {name}", name=archivePath.name)


class UpdateState(IntEnum):
    IDLE = auto()
    CHECKING = auto()
    AVAILABLE = auto()
    DOWNLOADING = auto()
    READY = auto()
    FAILED = auto()


@dataclass(frozen=True)
class UpdateInfo:
    targetId: str = "app"
    label: str = ""
    currentVersion: str = VERSION
    latestVersion: str = ""
    state: UpdateState = UpdateState.IDLE
    progress: float = 0.0
    error: TaskError | None = None
    canSelfUpdate: bool = False
    releaseUrl: str = RELEASES_PAGE_URL
    downloadUrl: str = ""
    upgradeCommand: str = ""

    def toDict(self, *, ignoredVersion: str = "") -> dict[str, Any]:
        return {
            "targetId": self.targetId,
            "label": self.label,
            "currentVersion": self.currentVersion,
            "latestVersion": self.latestVersion,
            "version": self.latestVersion,
            "state": self.state.name.lower(),
            "progress": round(float(self.progress), 2),
            "error": self.error.toDict() if self.error else None,
            "canSelfUpdate": self.canSelfUpdate,
            "releaseUrl": self.releaseUrl,
            "downloadUrl": self.downloadUrl,
            "upgradeCommand": self.upgradeCommand,
            "ignoredVersion": ignoredVersion,
        }


def _httpGetJsonSync(url: str, timeout: float = 15.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/vnd.github+json, application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout, context=_strictSslContext()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _httpDownloadFileSync(
    url: str,
    dest: Path,
    onProgress: Callable[[float], None],
    timeout: float = 30.0,
) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(req, timeout=timeout, context=_strictSslContext()) as resp:
        totalRaw = resp.headers.get("Content-Length") or "0"
        total = int(totalRaw) if totalRaw.isdigit() else 0
        received = 0
        with open(dest, "wb") as f:
            while chunk := resp.read(64 * 1024):
                f.write(chunk)
                received += len(chunk)
                if total > 0:
                    onProgress(min(99.0, received * 100.0 / total))


def _sha256File(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(128 * 1024):
            h.update(chunk)
    return h.hexdigest().lower()


class NasUpdateService:
    """Self-update service for NAS backend (ADR 0037 compliant)."""

    changed = Signal(object)

    def __init__(
        self,
        coroutineRunner: Any,
        *,
        platform: str = "fnos",
        appDir: Path | None = None,
        dataDir: Path | None = None,
        updaterPath: Path | None = None,
        startCmd: Path | None = None,
        currentVersion: str = VERSION,
        fetchJsonFn: Callable[[str], Awaitable[dict[str, Any]]] | None = None,
        downloadFn: Callable[[str, Path, Callable[[float], None]], Awaitable[None]] | None = None,
        onShutdown: Callable[[], None] | None = None,
    ) -> None:
        self._coroutineRunner = coroutineRunner
        self._platform = platform
        self._appDir = (appDir or Path(".")).resolve()
        self._dataDir = (dataDir or (self._appDir / ".dev_data")).resolve()
        self._stagingDir = self._dataDir / "update_staging"
        self._updaterPath = updaterPath or (self._appDir / "updater")
        self._startCmd = startCmd or (self._appDir.parent / "cmd" / "main")
        self._currentVersion = currentVersion
        self._fetchJsonFn = fetchJsonFn or (lambda url: asyncio.to_thread(_httpGetJsonSync, url))
        self._downloadFn = downloadFn or (lambda url, dest, cb: asyncio.to_thread(_httpDownloadFileSync, url, dest, cb))
        self._onShutdown = onShutdown
        self._versionsData: dict[str, Any] = {}
        self._releaseNotesCache: dict[str, dict[str, Any]] = {}
        self._infos: dict[str, UpdateInfo] = {
            "app": UpdateInfo(
                targetId="app",
                label=f"Ghost Downloader {currentVersion}",
                currentVersion=currentVersion,
                canSelfUpdate=self.canSelfUpdate(),
                upgradeCommand=DOCKER_UPGRADE_CMD if platform == "docker" else "",
            )
        }

    def infoById(self, targetId: str = "app") -> UpdateInfo | None:
        return self._infos.get(targetId)

    def canSelfUpdate(self) -> bool:
        """ADR 0037: Docker never self-updates; Linux/fnOS requires updater binary + writable appDir & parent."""
        if self._platform == "docker":
            return False
        if not self._updaterPath.is_file():
            return False
        if not os.access(self._appDir, os.W_OK):
            return False
        if sys.platform == "linux" and not os.access(self._appDir.parent, os.W_OK):
            return False
        return True

    def check(self) -> None:
        self._coroutineRunner.submit(self._check())

    def download(self, targetId: str = "app") -> None:
        self._coroutineRunner.submit(self._download(targetId))

    def _emit(self, targetId: str, state: UpdateState, **fields: Any) -> UpdateInfo:
        prev = self._infos.get(targetId) or UpdateInfo(targetId=targetId, currentVersion=self._currentVersion)
        info = replace(
            prev,
            state=state,
            canSelfUpdate=self.canSelfUpdate(),
            upgradeCommand=DOCKER_UPGRADE_CMD if self._platform == "docker" else "",
            **fields,
        )
        self._infos[targetId] = info
        self.changed.emit(info)
        return info

    async def _fetchVersionsData(self) -> dict[str, Any] | None:
        try:
            data = await self._fetchJsonFn(VERSIONS_JSON_URL)
            if isinstance(data, dict) and data.get("app"):
                return data
        except Exception as e:
            logger.debug("Fetch versions.json failed, falling back to GitHub Releases API: {}", e)
        try:
            rel = await self._fetchJsonFn(f"{RELEASES_API_BASE}/latest")
            if isinstance(rel, dict) and rel.get("tag_name"):
                ver = str(rel["tag_name"]).lstrip("vV")
                assets = rel.get("assets") or []
                onlineFpk = next((a for a in assets if str(a.get("name", "")).endswith("-online.fpk")), None)
                anyFpk = onlineFpk or next((a for a in assets if str(a.get("name", "")).endswith(".fpk")), None)
                return {
                    "app": {
                        "version": ver,
                        "releaseUrl": rel.get("html_url") or f"{RELEASES_PAGE_URL}/tag/v{ver}",
                        "fnos": {
                            "url": anyFpk.get("browser_download_url", "") if anyFpk else "",
                            "file": anyFpk.get("name", "") if anyFpk else "",
                            "sha256": _normalizeSha256(str(anyFpk.get("digest", ""))) if anyFpk else "",
                        },
                    }
                }
        except Exception as e:
            logger.debug("Fallback GitHub Releases API check failed: {}", e)
        return None

    async def _check(self) -> None:
        cur = self._infos.get("app")
        if cur is not None and cur.state in (UpdateState.CHECKING, UpdateState.DOWNLOADING):
            return
        self._emit("app", UpdateState.CHECKING, error=None)
        data = await self._fetchVersionsData()
        if data is None:
            self._emit("app", UpdateState.FAILED, error=TaskError("无法获取版本信息，请检查网络连接"))
            return
        self._versionsData = data
        appData = data.get("app") or {}
        latest = str(appData.get("version") or "").strip().lstrip("vV")
        releaseUrl = str(appData.get("releaseUrl") or (f"{RELEASES_PAGE_URL}/tag/v{latest}" if latest else RELEASES_PAGE_URL))
        fnosInfo = appData.get("fnos") if isinstance(appData.get("fnos"), dict) else {}
        downloadUrl = str(fnosInfo.get("url") or fnosInfo.get("onlineUrl") or "")

        if latest and isNewer(self._currentVersion, latest):
            self._emit(
                "app",
                UpdateState.AVAILABLE,
                label=f"Ghost Downloader {latest}",
                latestVersion=latest,
                releaseUrl=releaseUrl,
                downloadUrl=downloadUrl,
                progress=0.0,
                error=None,
            )
        else:
            self._emit(
                "app",
                UpdateState.IDLE,
                label=f"Ghost Downloader {self._currentVersion}",
                latestVersion=latest or self._currentVersion,
                releaseUrl=releaseUrl,
                downloadUrl="",
                progress=0.0,
                error=None,
            )

    def _resolveArtifact(self) -> tuple[str, str, str]:
        appData = self._versionsData.get("app") or {}
        fnosInfo = appData.get("fnos") if isinstance(appData.get("fnos"), dict) else {}
        # Support either flat {url, file, sha256} or nested {online: {url, file, sha256}}
        entry = fnosInfo.get("online") if isinstance(fnosInfo.get("online"), dict) else fnosInfo
        url = str(entry.get("url") or "").strip()
        filename = str(entry.get("file") or (url.rsplit("/", 1)[-1] if url else "update.fpk")).strip()
        sha256 = _normalizeSha256(str(entry.get("sha256") or ""))
        return url, filename, sha256

    async def _download(self, targetId: str) -> None:
        info = self._infos.get(targetId)
        if info is None or info.state not in (UpdateState.AVAILABLE, UpdateState.FAILED):
            return
        if not self.canSelfUpdate():
            self._emit(targetId, UpdateState.FAILED, error=TaskError("当前环境不支持应用内自更新，请按指引手动升级"))
            return
        url, filename, expectedSha = self._resolveArtifact()
        if not url:
            self._emit(targetId, UpdateState.FAILED, error=TaskError("未找到可用的更新包下载地址"))
            return
        if not expectedSha:
            self._emit(targetId, UpdateState.FAILED, error=TaskError("更新清单缺少 SHA-256 校验值，已拒绝下载"))
            return

        self._emit(targetId, UpdateState.DOWNLOADING, progress=0.0, error=None)
        self._stagingDir.mkdir(parents=True, exist_ok=True)
        archivePath = self._stagingDir / filename
        stagedDir = self._stagingDir / "app_new"
        lastPct = -1

        def reportProgress(pct: float) -> None:
            nonlocal lastPct
            rounded = int(pct)
            if rounded != lastPct:
                lastPct = rounded
                self._emit(targetId, UpdateState.DOWNLOADING, progress=float(rounded))

        try:
            await self._downloadFn(url, archivePath, reportProgress)
            actualSha = await asyncio.to_thread(_sha256File, archivePath)
            if actualSha != expectedSha:
                archivePath.unlink(missing_ok=True)
                raise TaskError("更新包 SHA-256 校验失败，已删除可疑文件")
            await asyncio.to_thread(safeExtractArchive, archivePath, stagedDir)
            archivePath.unlink(missing_ok=True)
            self._emit(targetId, UpdateState.READY, progress=100.0, error=None)
        except Exception as e:
            archivePath.unlink(missing_ok=True)
            logger.opt(exception=e).error("NAS update download failed")
            self._emit(targetId, UpdateState.FAILED, error=toTaskError(e))

    def apply(self) -> bool:
        info = self._infos.get("app")
        stagedDir = self._stagingDir / "app_new"
        if info is None or info.state != UpdateState.READY:
            return False
        if not self.canSelfUpdate() or not stagedDir.is_dir():
            return False

        env = {
            **os.environ,
            "GD_UPDATER_LOG_DIR": str(self._dataDir),
            "GD_UPDATER_START_ARG": "start",
        }
        cmd = [
            str(self._updaterPath),
            str(os.getpid()),
            str(self._appDir),
            str(self._startCmd),
            str(stagedDir),
            info.latestVersion,
        ]
        try:
            subprocess.Popen(
                cmd,
                env=env,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as e:
            logger.opt(exception=e).error("Failed to spawn updater {}", cmd)
            self._emit("app", UpdateState.FAILED, error=TaskError("无法启动更新程序: {reason}", reason=str(e)))
            return False

        if self._onShutdown is not None:
            self._onShutdown()
        else:
            try:
                loop = asyncio.get_running_loop()
                loop.call_later(0.5, lambda: os.kill(os.getpid(), signal.SIGTERM))
            except RuntimeError:
                pass
        return True

    async def releaseNotes(self, version: str = "") -> dict[str, Any]:
        clean = (version or (self._infos["app"].latestVersion if "app" in self._infos else "") or self._currentVersion).strip().lstrip("vV")
        if clean in self._releaseNotesCache:
            return self._releaseNotesCache[clean]
        fallbackUrl = f"{RELEASES_PAGE_URL}/tag/v{clean}" if clean else RELEASES_PAGE_URL
        try:
            url = f"{RELEASES_API_BASE}/tags/v{clean}" if clean else f"{RELEASES_API_BASE}/latest"
            rel = await self._fetchJsonFn(url)
            note = {
                "version": str(rel.get("tag_name") or clean).lstrip("vV"),
                "publishedAt": str(rel.get("published_at") or ""),
                "body": str(rel.get("body") or ""),
                "releaseUrl": str(rel.get("html_url") or fallbackUrl),
                "prerelease": bool(rel.get("prerelease", False)),
            }
            self._releaseNotesCache[clean] = note
            return note
        except Exception as e:
            logger.debug("Fetch release notes failed for {}: {}", clean, e)
            return {
                "version": clean,
                "publishedAt": "",
                "body": "",
                "releaseUrl": fallbackUrl,
                "prerelease": False,
            }
