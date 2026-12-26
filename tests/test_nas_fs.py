"""Security and functional tests for server/nas_fs.py."""
from __future__ import annotations

from pathlib import Path

import pytest

from server.nas_fs import FsError, NasFilesystem, RootSpec


def test_list_roots_and_dir_sorting(tmp_path: Path) -> None:
    root = tmp_path / "downloads"
    root.mkdir()
    (root / "b_file.txt").write_text("hello", encoding="utf-8")
    (root / "a_dir").mkdir()
    (root / "z_dir").mkdir()

    fs = NasFilesystem([root])
    roots_info = fs.listRoots()
    assert len(roots_info["roots"]) == 1
    assert roots_info["defaultFolder"] == str(root.resolve())

    listing = fs.listDir()
    assert listing["parent"] is None
    names = [e["name"] for e in listing["entries"]]
    assert names == ["a_dir", "z_dir", "b_file.txt"]

    dirs_only = fs.listDir(dirsOnly=True)
    assert [e["name"] for e in dirs_only["entries"]] == ["a_dir", "z_dir"]

    sub_listing = fs.listDir(str(root / "a_dir"))
    assert sub_listing["parent"] == str(root.resolve())


def test_path_traversal_blocked(tmp_path: Path) -> None:
    allowed = tmp_path / "downloads"
    secret = tmp_path / "downloads_secret"
    allowed.mkdir()
    secret.mkdir()
    (secret / "passwd.txt").write_text("secret", encoding="utf-8")

    fs = NasFilesystem([allowed])

    # Parent traversal
    with pytest.raises(FsError) as exc:
        fs.listDir(str(allowed / ".."))
    assert exc.value.status == 403

    # Sibling prefix attack (/downloads_secret vs /downloads)
    with pytest.raises(FsError) as exc:
        fs.listDir(str(secret))
    assert exc.value.status == 403

    with pytest.raises(FsError) as exc:
        fs.resolveDownloadFile(str(secret / "passwd.txt"))
    assert exc.value.status == 403


def test_mkdir_validation_and_creation(tmp_path: Path) -> None:
    root = tmp_path / "downloads"
    root.mkdir()
    fs = NasFilesystem([root])

    created = fs.mkdir(str(root), "Anime")
    assert Path(created["path"]).is_dir()

    for bad_name in ("", "..", "a/b", "a\\b"):
        with pytest.raises(FsError) as exc:
            fs.mkdir(str(root), bad_name)
        assert exc.value.status == 400

    with pytest.raises(FsError) as exc:
        fs.mkdir(str(tmp_path / "outside"))
    assert exc.value.status == 403


def test_download_file_validation(tmp_path: Path) -> None:
    root = tmp_path / "downloads"
    root.mkdir()
    f = root / "sample.bin"
    f.write_bytes(b"0123456789")

    fs = NasFilesystem([root])
    assert fs.resolveDownloadFile(str(f)) == f.resolve()

    with pytest.raises(FsError) as exc:
        fs.resolveDownloadFile(str(root))
    assert exc.value.status == 400


def test_roots_share_vs_authorized_and_metadata(tmp_path: Path) -> None:
    share_dir = tmp_path / "GhostDownloader" / "downloads"
    share_dir.mkdir(parents=True)
    auth_rw = tmp_path / "Movies"
    auth_rw.mkdir()
    auth_ro = tmp_path / "ReadOnlyArchive"
    auth_ro.mkdir()
    offline = tmp_path / "UnpluggedUSB"

    fs = NasFilesystem(
        [
            RootSpec(share_dir, source="share"),
            # Duplicate of share_dir in authorized should deduplicate and keep source="share"
            RootSpec(share_dir, source="authorized"),
            RootSpec(auth_rw, source="authorized"),
            RootSpec(auth_ro, source="authorized"),
            RootSpec(offline, source="authorized"),
        ],
        defaultFolder=share_dir,
        checkWritable=lambda p: p.resolve() != auth_ro.resolve() and p.exists(),
    )

    info = fs.listRoots()
    assert info["defaultRoot"] == str(share_dir.resolve())
    assert info["defaultFolder"] == str(share_dir.resolve())
    assert len(info["roots"]) == 4

    by_path = {r["path"]: r for r in info["roots"]}
    share_meta = by_path[str(share_dir.resolve())]
    assert share_meta["source"] == "share"
    assert share_meta["isDefault"] is True
    assert share_meta["exists"] is True
    assert share_meta["writable"] is True
    assert isinstance(share_meta["freeBytes"], int) and share_meta["freeBytes"] >= 0
    assert isinstance(share_meta["totalBytes"], int) and share_meta["totalBytes"] > 0

    ro_meta = by_path[str(auth_ro.resolve())]
    assert ro_meta["source"] == "authorized"
    assert ro_meta["isDefault"] is False
    assert ro_meta["exists"] is True
    assert ro_meta["writable"] is False

    offline_meta = by_path[str(offline.resolve())]
    assert offline_meta["exists"] is False
    assert offline_meta["writable"] is False
    assert offline_meta["freeBytes"] is None
    assert offline_meta["totalBytes"] is None

    # listDir includes writable, freeBytes, defaultRoot
    ro_listing = fs.listDir(str(auth_ro))
    assert ro_listing["writable"] is False
    assert ro_listing["defaultRoot"] == str(share_dir.resolve())
    assert isinstance(ro_listing["freeBytes"], int)

    # mkdir in read-only dir returns structured READ_ONLY_DIR with defaultRoot
    with pytest.raises(FsError) as exc:
        fs.mkdir(str(auth_ro), "Sub")
    assert exc.value.code == "READ_ONLY_DIR"
    assert exc.value.status == 403
    assert exc.value.params["defaultRoot"] == str(share_dir.resolve())


def test_build_default_nas_fs_env_no_double_downloads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from server.main import build_default_nas_fs

    share = tmp_path / "GhostDownloader" / "downloads"
    share.mkdir(parents=True)
    extra = tmp_path / "Media"
    extra.mkdir()

    monkeypatch.setenv("TRIM_DATA_SHARE_PATHS", str(share))
    monkeypatch.setenv("TRIM_DATA_ACCESSIBLE_PATHS", str(extra))

    fs = build_default_nas_fs()
    info = fs.listRoots()
    # Must NOT nest /downloads/downloads
    assert info["defaultRoot"] == str(share.resolve())
    assert not info["defaultRoot"].endswith("downloads\\downloads")
    assert not info["defaultRoot"].endswith("downloads/downloads")
    sources = {r["path"]: r["source"] for r in info["roots"]}
    assert sources[str(share.resolve())] == "share"
    assert sources[str(extra.resolve())] == "authorized"
