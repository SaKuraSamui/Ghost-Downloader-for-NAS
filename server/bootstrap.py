"""Configure sys.path and override finder for vendor_engine + fnOS overrides."""
from __future__ import annotations

import importlib.abc
import importlib.util
import sys
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parent
OVERRIDES_DIR = SERVER_DIR / "overrides"
VENDOR_ENGINE_DIR = SERVER_DIR / "vendor_engine"

OVERRIDDEN_MODULES: dict[str, Path] = {
    "app.config.paths": OVERRIDES_DIR / "app" / "config" / "paths.py",
    "app.config.cfg": OVERRIDES_DIR / "app" / "config" / "cfg.py",
    "app.platform.file_watcher": OVERRIDES_DIR / "app" / "platform" / "file_watcher.py",
    "app.platform.file_association": OVERRIDES_DIR / "app" / "platform" / "file_association.py",
    "app.services.port_listener": OVERRIDES_DIR / "app" / "services" / "port_listener.py",
}


class _OverrideFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname: str, path=None, target=None):
        override = OVERRIDDEN_MODULES.get(fullname)
        return importlib.util.spec_from_file_location(fullname, override) if override and override.is_file() else None


_installed = False


def setup_engine_paths(vendor_dir: Path | None = None) -> None:
    global _installed
    engine_dir = (vendor_dir or VENDOR_ENGINE_DIR).resolve()
    for p in (str(engine_dir), str(engine_dir / "features")):
        if p not in sys.path:
            sys.path.insert(0, p)
    if not _installed:
        sys.meta_path.insert(0, _OverrideFinder())
        _installed = True
