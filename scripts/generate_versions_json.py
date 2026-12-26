#!/usr/bin/env python3
"""Generate root versions.json by scanning dist/ artifacts and manifests."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_REPO = "SaKuraSamui/Ghost-Downloader-for-NAS"
DEFAULT_DIST_DIR = REPO_ROOT / "dist"
DEFAULT_OUTPUT = REPO_ROOT / "versions.json"
FPK_MANIFEST = REPO_ROOT / "fpk" / "manifest"
PACK_MANIFEST = REPO_ROOT / "desktop-pack" / "fnos_pack" / "manifest.toml"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def read_fpk_version() -> str:
    if FPK_MANIFEST.is_file():
        for line in FPK_MANIFEST.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*version\s*=\s*(\S+)\s*$", line)
            if m:
                return m.group(1)
    return "4.7.1"


def read_pack_manifest() -> tuple[str, str]:
    if PACK_MANIFEST.is_file():
        data = tomllib.loads(PACK_MANIFEST.read_text(encoding="utf-8"))
        pack_tbl = data.get("pack") if isinstance(data.get("pack"), dict) else data
        return str(pack_tbl.get("version", "4.7.1")), str(pack_tbl.get("gdMinVersion", "4.6.0"))
    return "4.7.1", "4.6.0"


def artifact_entry(dist_dir: Path, filename: str, base_download_url: str) -> dict[str, object]:
    entry: dict[str, object] = {
        "filename": filename,
        "url": f"{base_download_url}/{filename}",
    }
    path = dist_dir / filename
    if path.is_file():
        entry["size"] = path.stat().st_size
        entry["sha256"] = sha256_file(path)
    return entry


def build_versions_payload(
    *,
    repo: str,
    app_version: str,
    fpk_version: str,
    release_tag: str,
    pack_version: str,
    gd_min_version: str,
    dist_dir: Path,
) -> dict[str, object]:
    base_download_url = f"https://github.com/{repo}/releases/download/{release_tag}"
    owner_lower = repo.split("/", 1)[0].lower()

    online_fpk = f"com.xychr.ghostdownloader-{fpk_version}-online.fpk"
    offline_fpk = f"com.xychr.ghostdownloader-{fpk_version}-offline.fpk"
    tag_ver = release_tag.lstrip("v")

    return {
        "schemaVersion": 1,
        "repo": repo,
        "app": {
            "version": app_version,
            "releaseTag": release_tag,
            "releaseUrl": f"https://github.com/{repo}/releases/tag/{release_tag}",
            "fnos": {
                "online": artifact_entry(dist_dir, online_fpk, base_download_url),
                "offline": artifact_entry(dist_dir, offline_fpk, base_download_url),
            },
            "docker": {
                "image": f"ghcr.io/{owner_lower}/ghost-downloader-nas:latest",
                "composeUrl": f"{base_download_url}/docker-compose.yml",
                "offline": {
                    "amd64": artifact_entry(
                        dist_dir,
                        f"ghost-downloader-nas-{tag_ver}-linux-amd64.tar.gz",
                        base_download_url,
                    ),
                    "arm64": artifact_entry(
                        dist_dir,
                        f"ghost-downloader-nas-{tag_ver}-linux-arm64.tar.gz",
                        base_download_url,
                    ),
                },
            },
        },
        "packs": {
            "fnos_pack": {
                "id": "fnos_pack",
                "version": pack_version,
                "gdMinVersion": gd_min_version,
                **artifact_entry(dist_dir, "fnos_pack.zip", base_download_url),
            }
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 Ghost Downloader for NAS 的 versions.json")
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub 仓库 owner/name")
    parser.add_argument("--version", default=None, help="覆盖 app.version（默认读取 fpk/manifest）")
    parser.add_argument("--tag", default=None, help="Release tag（默认 v<app.version>）")
    parser.add_argument("--pack-version", default=None, help="覆盖 fnos_pack 版本（默认读取 manifest.toml）")
    parser.add_argument("--dist-dir", default=str(DEFAULT_DIST_DIR), help="产物目录（默认 dist/）")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="输出路径（默认 versions.json）")
    args = parser.parse_args()

    fpk_version = read_fpk_version()
    manifest_pack_ver, gd_min_version = read_pack_manifest()
    app_version = args.version or manifest_pack_ver or fpk_version
    release_tag = args.tag or f"v{app_version}"
    pack_version = args.pack_version or manifest_pack_ver

    payload = build_versions_payload(
        repo=args.repo,
        app_version=app_version,
        fpk_version=fpk_version,
        release_tag=release_tag,
        pack_version=pack_version,
        gd_min_version=gd_min_version,
        dist_dir=Path(args.dist_dir).expanduser().resolve(),
    )

    out_path = Path(args.output).expanduser().resolve()
    out_path.write_bytes((json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    print(f"[generate_versions_json] Wrote {out_path} (app={app_version}, tag={release_tag}, fnos_pack={pack_version})")


if __name__ == "__main__":
    main()
