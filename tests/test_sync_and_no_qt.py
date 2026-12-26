"""Verify scripts/sync_engine.py output and zero PySide6/qfluentwidgets runtime imports."""
from __future__ import annotations

import importlib
import importlib.abc
import sys
from pathlib import Path

import pytest

from scripts.sync_engine import DEFAULT_UPSTREAM, HEADLESS_PACKS, sync_engine


class _BlockQtFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname: str, path=None, target=None):
        if fullname == "PySide6" or fullname.startswith("PySide6.") or fullname == "qfluentwidgets" or fullname.startswith("qfluentwidgets."):
            raise ImportError(f"Blocked Qt import in headless test: {fullname}")
        return None


def test_sync_engine_excludes_qt_and_jack_yao(tmp_path: Path) -> None:
    if not DEFAULT_UPSTREAM.is_dir():
        pytest.skip(f"GD3 source not available at {DEFAULT_UPSTREAM}")

    dest = tmp_path / "vendor_engine"
    stats = sync_engine(DEFAULT_UPSTREAM, dest)

    assert stats["app_files"] > 20
    assert stats["packs"] == len(HEADLESS_PACKS) == 13
    assert (dest / "upstream_bridge.py").is_file()
    assert (dest / "upstream_cfg.py").is_file()

    # Excluded desktop/Qt modules must not exist
    assert not (dest / "app" / "view").exists()
    assert not (dest / "app" / "startup.py").exists()
    assert not (dest / "app" / "signal_bus.py").exists()
    assert not (dest / "app" / "config" / "cfg.py").exists()
    assert not (dest / "app" / "config" / "paths.py").exists()
    assert not (dest / "app" / "platform" / "desktop.py").exists()
    assert not (dest / "features" / "jack_yao").exists()

    # Every headless pack must have manifest.toml and no desktop cards.py
    for pack in HEADLESS_PACKS:
        pack_dir = dest / "features" / pack
        assert (pack_dir / "manifest.toml").is_file()
        assert not (pack_dir / "cards.py").exists()
        assert not (pack_dir / "setting_cards.py").exists()
        assert not (pack_dir / "detail_cards.py").exists()


def test_zero_pyside6_runtime_import() -> None:
    blocker = _BlockQtFinder()
    sys.meta_path.insert(0, blocker)
    try:
        from server.bootstrap import setup_engine_paths

        setup_engine_paths()
        for mod_name in (
            "app.config.paths",
            "app.config.cfg",
            "app.platform.file_watcher",
            "app.platform.file_association",
            "app.signal",
            "app.engine",
            "server.bridge",
        ):
            mod = importlib.import_module(mod_name)
            assert mod is not None
        assert "PySide6" not in sys.modules
        assert "qfluentwidgets" not in sys.modules
    finally:
        sys.meta_path.remove(blocker)
