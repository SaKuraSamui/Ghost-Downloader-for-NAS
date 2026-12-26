"""fnOS platform path resolution."""
from __future__ import annotations

import os
from pathlib import Path


def _parsePathList(raw: str) -> list[Path]:
    return list(dict.fromkeys(Path(e.strip()) for e in raw.split(os.pathsep) if e.strip()))


def getShareRoots() -> tuple[Path, ...]:
    roots = [p for name in ("TRIM_DATA_SHARE_PATHS", "GD_SHARE_PATHS") for p in _parsePathList(os.environ.get(name, ""))]
    return tuple(dict.fromkeys(roots))


def getAuthorizedRoots() -> tuple[Path, ...]:
    return tuple(_parsePathList(os.environ.get("TRIM_DATA_ACCESSIBLE_PATHS", "")))


def getAccessibleRoots() -> tuple[Path, ...]:
    return tuple(dict.fromkeys([*getShareRoots(), *getAuthorizedRoots()]))


_DEFAULT_DATA_DIR = Path(__file__).resolve().parents[4] / ".dev_data"
_IS_DOCKER = (
    (os.environ.get("GD_PLATFORM") or "").strip().lower() == "docker"
    or (not os.environ.get("TRIM_PKGVAR") and not os.environ.get("TRIM_APPDEST") and Path("/.dockerenv").exists())
)
APP_DATA_DIR = Path(
    os.environ.get("TRIM_PKGVAR")
    or os.environ.get("GD_DATA_DIR")
    or ("/config" if _IS_DOCKER else _DEFAULT_DATA_DIR)
)
USER_DATA_DIR = APP_DATA_DIR
SHARE_ROOTS: tuple[Path, ...] = getAccessibleRoots()
_DOCKER_ROOTS = tuple(
    dict.fromkeys(
        Path(part.strip())
        for chunk in os.environ.get("GD_DOWNLOAD_ROOTS", "").split(",")
        for part in chunk.split(os.pathsep)
        if part.strip()
    )
)
DOWNLOAD_DIR = (
    Path(os.environ["GD_DOWNLOAD_DIR"]) if os.environ.get("GD_DOWNLOAD_DIR")
    else (_DOCKER_ROOTS[0] if _DOCKER_ROOTS else (Path("/downloads") if _IS_DOCKER else (SHARE_ROOTS[0] if SHARE_ROOTS else APP_DATA_DIR / "downloads")))
)

for _d in (APP_DATA_DIR, DOWNLOAD_DIR):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

if os.environ.get("GD_FEATURES_DIR"):
    FEATURES_DIR = Path(os.environ["GD_FEATURES_DIR"])
else:
    import features  # type: ignore[import-not-found]
    FEATURES_DIR = Path(features.__path__[0])

SEED_FEATURES_DIR = FEATURES_DIR
EXECUTABLE_DIR = Path(os.environ.get("TRIM_APPDEST", "."))
APP_DIR = EXECUTABLE_DIR
EXTENSION_DIR = DOWNLOAD_DIR / "GhostDownloaderExtension"


def isPortable() -> bool:
    return False
