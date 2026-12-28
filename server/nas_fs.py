"""Safe NAS filesystem browser, mkdir, and download resolver confined to allowed roots."""
from __future__ import annotations

import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

RootSource = Literal["share", "authorized", "mount"]


class FsError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, params: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code, self.message, self.status, self.params = code, message, status, params or {}


@dataclass(frozen=True)
class RootSpec:
    path: Path
    source: RootSource = "share"
    label: str | None = None


def _defaultWritable(path: Path) -> bool:
    if not path.is_dir():
        return False
    if hasattr(os, "statvfs") and hasattr(os, "ST_RDONLY"):
        try:
            if os.statvfs(path).f_flag & os.ST_RDONLY:
                return False
        except OSError:
            pass
    return os.access(path, os.W_OK | os.X_OK)


def _diskUsage(path: Path) -> tuple[int | None, int | None]:
    try:
        u = shutil.disk_usage(path)
        return u.free, u.total
    except OSError:
        return None, None


class NasFilesystem:
    def __init__(
        self,
        roots: list[Path | RootSpec],
        defaultFolder: Path | None = None,
        *,
        checkWritable: Callable[[Path], bool] | None = None,
    ) -> None:
        self._checkWritable = checkWritable or _defaultWritable
        specs: list[RootSpec] = []
        seen: dict[Path, int] = {}
        for item in roots:
            spec = (
                RootSpec(item.path.resolve(), item.source, item.label)
                if isinstance(item, RootSpec)
                else RootSpec(Path(item).resolve(), "share")
            )
            if spec.path in seen:
                idx = seen[spec.path]
                if specs[idx].source != "share" and spec.source == "share":
                    specs[idx] = spec
                continue
            seen[spec.path] = len(specs)
            specs.append(spec)
        if not specs:
            raise ValueError("NasFilesystem requires at least one allowed root")
        self._specs = tuple(specs)
        self._roots = tuple(s.path for s in specs)
        self._isMountMode = all(s.source == "mount" for s in specs)
        candidate = (defaultFolder or self._roots[0]).resolve()
        self._defaultFolder = candidate if self._matchingRoot(candidate) else self._roots[0]

    @property
    def isMountMode(self) -> bool:
        return self._isMountMode

    @property
    def roots(self) -> tuple[Path, ...]:
        return self._roots

    @property
    def defaultFolder(self) -> Path:
        return self._defaultFolder

    def _errParams(self, path: Path | str | None = None) -> dict[str, Any]:
        return {"defaultRoot": str(self._defaultFolder), **({"path": str(path)} if path is not None else {})}

    def isPathAllowed(self, rawPath: Path | str) -> bool:
        try:
            p = Path(rawPath) if isinstance(rawPath, str) else rawPath
            resolved = (p if p.is_absolute() else self._defaultFolder / p).resolve()
            return self._matchingRoot(resolved) is not None
        except OSError:
            return False

    def _matchingRoot(self, candidate: Path) -> Path | None:
        for root in self._roots:
            if candidate == root or root in candidate.parents:
                return root
        return None

    def _rootDict(self, spec: RootSpec) -> dict[str, Any]:
        exists = spec.path.is_dir()
        writable = self._checkWritable(spec.path) if exists else False
        freeBytes, totalBytes = _diskUsage(spec.path) if exists else (None, None)
        label = spec.label or spec.path.name or str(spec.path)
        return {
            "name": label,
            "label": label,
            "path": str(spec.path),
            "source": spec.source,
            "isDefault": spec.path == self._defaultFolder,
            "exists": exists,
            "writable": writable,
            "freeBytes": freeBytes,
            "totalBytes": totalBytes,
        }

    def listRoots(self) -> dict[str, Any]:
        defaultStr = str(self._defaultFolder)
        return {"roots": [self._rootDict(s) for s in self._specs], "defaultRoot": defaultStr, "defaultFolder": defaultStr}

    def resolveSafePath(self, rawPath: str | None, *, mustExist: bool = True) -> Path:
        if not rawPath or not rawPath.strip():
            target = self._defaultFolder
        else:
            p = Path(rawPath.strip())
            target = (p if p.is_absolute() else self._defaultFolder / p).resolve()
        if self._matchingRoot(target) is None:
            msg = (
                "路径不在允许访问的 Docker 挂载目录范围内（请检查卷挂载与 GD_DOWNLOAD_ROOTS 配置）"
                if self._isMountMode
                else "路径不在允许访问的共享目录范围内"
            )
            raise FsError("PERMISSION_DENIED", msg, 403, self._errParams(rawPath))
        if mustExist and not target.exists():
            raise FsError("PATH_NOT_FOUND", f"路径不存在: {rawPath}", 404, self._errParams(target))
        return target

    def listDir(self, rawPath: str | None = None, *, dirsOnly: bool = False) -> dict[str, Any]:
        target = self.resolveSafePath(rawPath, mustExist=True)
        if not target.is_dir():
            raise FsError("NOT_A_DIRECTORY", f"目标不是目录: {target}", 400, self._errParams(target))
        root = self._matchingRoot(target)
        parent = str(target.parent) if root and target != root and self._matchingRoot(target.parent) else None

        entries: list[dict[str, Any]] = []
        try:
            with os.scandir(target) as it:
                for item in it:
                    try:
                        isDir = item.is_dir(follow_symlinks=True)
                        if dirsOnly and not isDir:
                            continue
                        if item.is_symlink():
                            resolved = Path(item.path).resolve()
                            if self._matchingRoot(resolved) is None:
                                continue
                        else:
                            resolved = target / item.name
                        st = item.stat(follow_symlinks=True)
                        entries.append({
                            "name": item.name, "path": str(resolved), "isDir": isDir,
                            "size": 0 if isDir else st.st_size, "modifiedAt": int(st.st_mtime),
                        })
                    except OSError:
                        continue
        except PermissionError as e:
            raise FsError("PERMISSION_DENIED", f"没有权限读取目录: {e}", 403, self._errParams(target)) from e

        entries.sort(key=lambda e: (not e["isDir"], e["name"].lower()))
        freeBytes, _ = _diskUsage(target)
        return {
            "path": str(target), "parent": parent, "writable": self._checkWritable(target),
            "freeBytes": freeBytes, "defaultRoot": str(self._defaultFolder),
            "roots": self.listRoots()["roots"], "entries": entries,
        }

    def mkdir(self, rawPath: str, name: str | None = None) -> dict[str, str]:
        if name is not None:
            cleaned = name.strip()
            if not cleaned or cleaned in {".", ".."} or "/" in cleaned or "\\" in cleaned:
                raise FsError("INVALID_NAME", "目录名称不合法", 400, self._errParams(rawPath))
            parent = self.resolveSafePath(rawPath, mustExist=True)
            if not parent.is_dir():
                raise FsError("NOT_A_DIRECTORY", "父路径不是目录", 400, self._errParams(parent))
            target = (parent / cleaned).resolve()
        else:
            if not rawPath or not rawPath.strip():
                raise FsError("INVALID_PATH", "目录路径不能为空", 400, self._errParams())
            p = Path(rawPath.strip())
            target = (p if p.is_absolute() else self._defaultFolder / p).resolve()
            parent = target.parent

        if self._matchingRoot(target) is None:
            msg = (
                "目标目录不在允许访问的 Docker 挂载目录范围内（请检查卷挂载与 GD_DOWNLOAD_ROOTS 配置）"
                if self._isMountMode
                else "目标目录不在允许访问的共享目录范围内"
            )
            raise FsError("PERMISSION_DENIED", msg, 403, self._errParams(target))
        if parent.exists() and not self._checkWritable(parent):
            msg = (
                "当前挂载目录为只读或 PUID/PGID 缺少写入权限"
                if self._isMountMode
                else "当前目录为只读或未授予写入权限"
            )
            raise FsError("READ_ONLY_DIR", msg, 403, self._errParams(parent))

        try:
            target.mkdir(parents=False, exist_ok=True)
        except FileNotFoundError as e:
            raise FsError("PATH_NOT_FOUND", "上级目录不存在", 404, self._errParams(parent)) from e
        except PermissionError as e:
            raise FsError("PERMISSION_DENIED", f"没有权限创建目录: {e}", 403, self._errParams(target)) from e
        except OSError as e:
            raise FsError("FS_ERROR", f"创建目录失败: {e}", 500, self._errParams(target)) from e
        return {"path": str(target)}

    def resolveDownloadFile(self, rawPath: str) -> Path:
        if not rawPath or not rawPath.strip():
            raise FsError("INVALID_PATH", "文件路径不能为空", 400, self._errParams())
        target = self.resolveSafePath(rawPath, mustExist=True)
        if not target.is_file():
            raise FsError("NOT_A_FILE", "只能下载常规文件", 400, self._errParams(target))
        return target
