#!/usr/bin/env python3
"""Sync headless Ghost-Downloader-3 engine, 13 Qt-free packs, and upstream Android Bridge/Config."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_UPSTREAM = Path(
    os.environ.get("GD3_SOURCE_DIR", str(REPO_ROOT / ".upstream" / "Ghost-Downloader-3"))
)
DEFAULT_DEST = REPO_ROOT / "server" / "vendor_engine"

APP_EXCLUDED_DIRS = {"view", "assets", "__pycache__"}
APP_EXCLUDED_REL_FILES = {
    "startup.py", "signal_bus.py", "cli.py", "markdown.py",
    "config/cfg.py", "config/paths.py",
    "models/market.py",
    "platform/application.py", "platform/cli_install.py", "platform/desktop.py",
    "platform/desktop_keepalive.py", "platform/desktop_notification.py",
    "platform/file_association.py", "platform/hidden_subprocess.py",
    "platform/instance.py", "platform/run_at_login.py", "platform/url_scheme.py",
    "platform/windows.py", "services/market_service.py", "services/plan.py",
}

HEADLESS_PACKS = (
    "http_pack", "ftp_pack", "github_pack", "huggingface_pack", "arxiv_pack",
    "bittorrent_pack", "ed2k_pack", "ffmpeg_pack", "m3u8_pack", "yt_dlp_pack",
    "bili_pack", "zip_pack", "wrapped_link_pack",
)
PACK_EXCLUDED_REL_FILES = {"cards.py", "setting_cards.py", "detail_cards.py", "web_tracker/card.py", "web_tracker/dialog.py"}

UPSTREAM_ANDROID_FILES = {
    "android/app/src/main/python/bridge.py": "upstream_bridge.py",
    "android/app/src/main/python/app/config/cfg.py": "upstream_cfg.py",
}


def _copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def sync_engine(source_root: Path, dest_root: Path) -> dict[str, int]:
    app_src, features_src = source_root / "app", source_root / "features"
    if not app_src.is_dir() or not features_src.is_dir():
        raise FileNotFoundError(f"Invalid GD3 source directory: {source_root}")

    if dest_root.exists():
        shutil.rmtree(dest_root)
    dest_root.mkdir(parents=True, exist_ok=True)

    app_count = 0
    for path in app_src.rglob("*.py"):
        rel = path.relative_to(app_src)
        if any(p in APP_EXCLUDED_DIRS for p in rel.parts) or rel.as_posix() in APP_EXCLUDED_REL_FILES:
            continue
        _copy(path, dest_root / "app" / rel)
        app_count += 1

    # Sync upstream Android bridge.py & cfg.py verbatim for zero-fork inheritance
    for src_rel, dst_name in UPSTREAM_ANDROID_FILES.items():
        src_file = source_root / src_rel
        if src_file.is_file():
            _copy(src_file, dest_root / dst_name)

    features_dst = dest_root / "features"
    features_dst.mkdir(parents=True, exist_ok=True)
    (features_dst / "__init__.py").write_text("", encoding="utf-8")

    pack_files = 0
    for pack in HEADLESS_PACKS:
        pack_src = features_src / pack
        if not pack_src.is_dir():
            raise FileNotFoundError(f"Expected pack not found: {pack_src}")
        for path in pack_src.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(pack_src)
            if "__pycache__" in rel.parts or rel.as_posix() in PACK_EXCLUDED_REL_FILES:
                continue
            if path.suffix == ".py" or path.name == "manifest.toml" or (len(rel.parts) >= 2 and rel.parts[0] == "lists"):
                _copy(path, features_dst / pack / rel)
                pack_files += 1

    return {"app_files": app_count, "packs": len(HEADLESS_PACKS), "pack_files": pack_files}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync GD3 headless engine, packs, and upstream Android bridge")
    parser.add_argument("--source", type=Path, default=DEFAULT_UPSTREAM, help="Path to Ghost-Downloader-3 repo")
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="Destination directory")
    parser.add_argument("--pull", action="store_true", help="Run git pull --ff-only on source repo before syncing")
    args = parser.parse_args(argv)

    src = args.source.resolve()
    if args.pull and (src / ".git").exists():
        subprocess.run(["git", "-C", str(src), "pull", "--ff-only"], check=True)

    stats = sync_engine(src, args.dest.resolve())
    print(f"Synced GD3 engine -> {args.dest}: {stats['app_files']} app files, {stats['packs']} packs ({stats['pack_files']} pack files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
