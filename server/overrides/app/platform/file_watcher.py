"""Linux inotify file watcher (libc.so.6) with Windows/macOS no-op fallback."""
from __future__ import annotations

import ctypes, ctypes.util, os, struct, sys
from collections.abc import Callable
from app.signal import Signal

_WATCH_MASK, _REMOVAL_MASK, _EVENT = 0x2 | 0x4 | 0x400 | 0x800, 0x400 | 0x800 | 0x8000, struct.Struct("iIII")


def _loadLibc():
    for candidate in (ctypes.util.find_library("c"), "libc.so.6", "libc.so"):
        if not candidate: continue
        try:
            libc = ctypes.CDLL(candidate, use_errno=True)
            libc.inotify_init1.argtypes = (ctypes.c_int,)
            libc.inotify_add_watch.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_uint32)
            libc.inotify_rm_watch.argtypes = (ctypes.c_int, ctypes.c_int)
            return libc
        except (OSError, AttributeError): continue
    return None


class NullFileWatcher:
    fileChanged = Signal()
    def __init__(self, loop=None, post: Callable | None = None): self._paths: set[str] = set()
    def addPath(self, path: str) -> None: self._paths.add(path)
    def removePath(self, path: str) -> None: self._paths.discard(path)
    def close(self) -> None: self._paths.clear()


class InotifyFileWatcher:
    fileChanged = Signal()

    def __init__(self, loop, post: Callable):
        self._loop, self._post = loop, post
        self._libc = _loadLibc() if sys.platform.startswith("linux") else None
        self._fd = self._libc.inotify_init1(os.O_CLOEXEC | os.O_NONBLOCK) if self._libc else -1
        self._wdToPath: dict[int, str] = {}
        self._pathToWd: dict[str, int] = {}
        if self._fd >= 0: loop.add_reader(self._fd, self._onReadable)

    @property
    def isActive(self) -> bool: return self._fd >= 0

    def addPath(self, path: str) -> None:
        if self._fd >= 0 and self._libc and path not in self._pathToWd and (wd := self._libc.inotify_add_watch(self._fd, path.encode(), _WATCH_MASK)) >= 0:
            self._wdToPath[wd] = path; self._pathToWd[path] = wd

    def removePath(self, path: str) -> None:
        if self._fd >= 0 and self._libc and (wd := self._pathToWd.pop(path, None)) is not None:
            self._wdToPath.pop(wd, None); self._libc.inotify_rm_watch(self._fd, wd)

    def close(self) -> None:
        if self._fd >= 0:
            try: self._loop.remove_reader(self._fd)
            except Exception: pass
            try: os.close(self._fd)
            except OSError: pass
            self._fd = -1
        self._wdToPath.clear(); self._pathToWd.clear()

    def _onReadable(self) -> None:
        try: data = os.read(self._fd, 4096)
        except BlockingIOError: return
        pos = 0
        while pos < len(data):
            wd, mask, _, nameLen = _EVENT.unpack_from(data, pos)
            pos += _EVENT.size + nameLen
            if (path := self._wdToPath.get(wd)) is None: continue
            if mask & _REMOVAL_MASK: self._wdToPath.pop(wd, None); self._pathToWd.pop(path, None)
            self._post(self.fileChanged.emit, path)


def createFileWatcher(loop, post: Callable):
    return w if sys.platform.startswith("linux") and (w := InotifyFileWatcher(loop, post)).isActive else NullFileWatcher(loop, post)
