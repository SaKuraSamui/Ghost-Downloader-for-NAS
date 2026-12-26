#!/usr/bin/env python3
"""Package desktop-pack/fnos_pack into dist/fnos_pack.zip for Ghost Downloader 3."""
from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
PACK_DIR = REPO_ROOT / "desktop-pack" / "fnos_pack"
DIST_DIR = REPO_ROOT / "dist"
OUTPUT_ZIP = DIST_DIR / "fnos_pack.zip"
IGNORE_SUFFIXES = {".pyc", ".pyo", ".qrc"}
IGNORE_NAMES = {".DS_Store", "Thumbs.db"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def buildDesktopPack(packDir: Path = PACK_DIR, outputZip: Path = OUTPUT_ZIP) -> Path:
    if not packDir.is_dir():
        raise FileNotFoundError(f"Pack directory not found: {packDir}")
    if not (packDir / "manifest.toml").is_file():
        raise FileNotFoundError(f"manifest.toml not found in {packDir}")

    outputZip.parent.mkdir(parents=True, exist_ok=True)
    fileCount = 0
    with zipfile.ZipFile(outputZip, "w", zipfile.ZIP_DEFLATED) as zf:
        for filePath in sorted(packDir.rglob("*")):
            if not filePath.is_file():
                continue
            if filePath.suffix in IGNORE_SUFFIXES or filePath.name in IGNORE_NAMES:
                continue
            rel = filePath.relative_to(packDir)
            if any(part == "__pycache__" for part in rel.parts):
                continue
            zf.write(filePath, rel.as_posix())
            fileCount += 1

    print(
        f"Built {outputZip} ({fileCount} files, {outputZip.stat().st_size} bytes, "
        f"sha256={sha256(outputZip)[:12]}...)"
    )
    return outputZip


if __name__ == "__main__":
    buildDesktopPack()
