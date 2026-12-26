"""Tests for NAS self-update engine (server/update_service.py + Bridge RPC integration)."""
from __future__ import annotations

import asyncio
import hashlib
import io
import tarfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from server.bridge import Bridge
from server.flow_hub import FlowHub
from server.nas_fs import NasFilesystem, RootSpec
from server.update_service import (
    DOCKER_UPGRADE_CMD,
    NasUpdateService,
    UpdateState,
    isNewer,
    parseVersion,
    safeExtractArchive,
)


class _LoopRunner:
    def __init__(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self.tasks: list[asyncio.Task] = []

    def submit(self, coro):
        t = self._loop.create_task(coro)
        self.tasks.append(t)
        return t


def test_parse_version_and_is_newer() -> None:
    assert parseVersion("4.7.1") == (4, 7, 1)
    assert parseVersion("v4.7.1.1") == (4, 7, 1, 1)
    assert parseVersion("4.7.0.0") == (4, 7)
    assert isNewer("4.7.1", "4.7.1.1") is True
    assert isNewer("4.7.1.1", "4.7.1") is False
    assert isNewer("4.7.1", "4.7.1") is False
    assert isNewer("4.7.1", "4.8.0") is True


def test_adr_0037_can_self_update_matrix(tmp_path: Path) -> None:
    app_dir = tmp_path / "app"
    app_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    updater = app_dir / "updater"

    # 1. Docker ALWAYS False even if updater binary exists and appDir is writable
    updater.write_bytes(b"#!/bin/sh\n")
    svc_docker = NasUpdateService(None, platform="docker", appDir=app_dir, dataDir=data_dir, updaterPath=updater)
    assert svc_docker.canSelfUpdate() is False
    assert svc_docker.infoById("app").upgradeCommand == DOCKER_UPGRADE_CMD

    # 2. fnOS without updater binary -> False
    updater.unlink()
    svc_no_bin = NasUpdateService(None, platform="fnos", appDir=app_dir, dataDir=data_dir, updaterPath=updater)
    assert svc_no_bin.canSelfUpdate() is False

    # 3. fnOS with updater binary & writable appDir -> True
    updater.write_bytes(b"#!/bin/sh\n")
    svc_ok = NasUpdateService(None, platform="fnos", appDir=app_dir, dataDir=data_dir, updaterPath=updater)
    assert svc_ok.canSelfUpdate() is True


def test_safe_extract_archive_blocks_traversal_and_symlinks(tmp_path: Path) -> None:
    from app.models.task import TaskError

    # 1. ZIP traversal blocked
    bad_zip = tmp_path / "bad_traversal.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../evil.txt", "pwned")
    with pytest.raises(TaskError):
        safeExtractArchive(bad_zip, tmp_path / "out1")

    # 2. ZIP symlink blocked
    sym_zip = tmp_path / "bad_symlink.zip"
    with zipfile.ZipFile(sym_zip, "w") as zf:
        zi = zipfile.ZipInfo("link.txt")
        zi.external_attr = (0o120777) << 16
        zf.writestr(zi, "/etc/passwd")
    with pytest.raises(TaskError):
        safeExtractArchive(sym_zip, tmp_path / "out2")

    # 3. TAR traversal & symlink blocked
    bad_tar = tmp_path / "bad.tar.gz"
    with tarfile.open(bad_tar, "w:gz") as tf:
        info = tarfile.TarInfo("../escape.txt")
        data = b"pwned"
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    with pytest.raises(TaskError):
        safeExtractArchive(bad_tar, tmp_path / "out3")

    sym_tar = tmp_path / "sym.tar.gz"
    with tarfile.open(sym_tar, "w:gz") as tf:
        info = tarfile.TarInfo("evil_link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tf.addfile(info)
    with pytest.raises(TaskError):
        safeExtractArchive(sym_tar, tmp_path / "out4")

    # 4. Clean .fpk containing nested app.tgz extracts cleanly
    inner_tgz = tmp_path / "app.tgz"
    with tarfile.open(inner_tgz, "w:gz") as tf:
        payload = b"print('ok')\n"
        ti = tarfile.TarInfo("server/main.py")
        ti.size = len(payload)
        tf.addfile(ti, io.BytesIO(payload))
    fpk = tmp_path / "update.fpk"
    with tarfile.open(fpk, "w:gz") as tf:
        tf.add(inner_tgz, arcname="app.tgz")

    out_ok = tmp_path / "out_ok"
    safeExtractArchive(fpk, out_ok)
    assert (out_ok / "server" / "main.py").read_text(encoding="utf-8") == "print('ok')\n"


@pytest.mark.asyncio
async def test_nas_update_service_check_sha256_tamper_download_and_apply(tmp_path: Path) -> None:
    loop = asyncio.get_running_loop()
    runner = _LoopRunner(loop)
    app_dir = tmp_path / "target"
    app_dir.mkdir()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    updater = app_dir / "updater"
    updater.write_bytes(b"#!/bin/sh\n")
    start_cmd = tmp_path / "cmd" / "main"
    start_cmd.parent.mkdir()
    start_cmd.write_bytes(b"#!/bin/sh\n")

    # Build a valid zip archive and compute its real SHA-256
    src_zip = tmp_path / "pkg.zip"
    with zipfile.ZipFile(src_zip, "w") as zf:
        zf.writestr("server/version.txt", "4.7.1.1")
    valid_bytes = src_zip.read_bytes()
    valid_sha = hashlib.sha256(valid_bytes).hexdigest()

    versions_payload = {
        "app": {
            "version": "4.7.1.1",
            "releaseUrl": "https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases/tag/v4.7.1.1",
            "fnos": {
                "url": "https://example.invalid/update.zip",
                "file": "update.zip",
                "sha256": f"sha256:{valid_sha}",
            },
        }
    }

    async def fake_fetch_json(url: str):
        if url.endswith("versions.json"):
            return versions_payload
        return {"tag_name": "v4.7.1.1", "body": "Release notes body", "html_url": "https://github.com/test/rel"}

    tamper_mode = {"tamper": True}

    async def fake_download(url: str, dest: Path, cb):
        cb(50.0)
        dest.write_bytes(b"TAMPERED_BYTES" if tamper_mode["tamper"] else valid_bytes)
        cb(99.0)

    shutdown_called = []
    svc = NasUpdateService(
        runner,
        platform="fnos",
        appDir=app_dir,
        dataDir=data_dir,
        updaterPath=updater,
        startCmd=start_cmd,
        currentVersion="4.7.1",
        fetchJsonFn=fake_fetch_json,
        downloadFn=fake_download,
        onShutdown=lambda: shutdown_called.append(True),
    )

    # 1. check() -> AVAILABLE
    await svc._check()
    info = svc.infoById("app")
    assert info is not None
    assert info.state == UpdateState.AVAILABLE
    assert info.latestVersion == "4.7.1.1"
    assert info.canSelfUpdate is True

    # 2. Tampered download -> FAILED and file deleted immediately
    await svc._download("app")
    info = svc.infoById("app")
    assert info.state == UpdateState.FAILED
    assert info.error is not None and "SHA-256" in info.error.message
    assert not (data_dir / "update_staging" / "update.zip").exists()

    # 3. Valid download -> READY & staged
    tamper_mode["tamper"] = False
    await svc._download("app")
    info = svc.infoById("app")
    assert info.state == UpdateState.READY
    assert info.progress == 100.0
    assert (data_dir / "update_staging" / "app_new" / "server" / "version.txt").read_text() == "4.7.1.1"

    # 4. apply() spawns updater with start_new_session=True & env vars
    with patch("server.update_service.subprocess.Popen", return_value=MagicMock()) as mock_popen:
        assert svc.apply() is True
        mock_popen.assert_called_once()
        args, kwargs = mock_popen.call_args
        cmd = args[0]
        assert cmd[0] == str(updater)
        assert cmd[2] == str(app_dir)
        assert cmd[3] == str(start_cmd)
        assert cmd[4] == str(data_dir / "update_staging" / "app_new")
        assert cmd[5] == "4.7.1.1"
        assert kwargs["start_new_session"] is True
        assert kwargs["env"]["GD_UPDATER_LOG_DIR"] == str(data_dir)
        assert kwargs["env"]["GD_UPDATER_START_ARG"] == "start"
        assert shutdown_called == [True]

    # 5. releaseNotes caches result
    notes = await svc.releaseNotes("4.7.1.1")
    assert notes["version"] == "4.7.1.1"
    assert notes["body"] == "Release notes body"


@pytest.mark.asyncio
async def test_bridge_update_rpcs_and_flow_hub_push(tmp_path: Path) -> None:
    share = tmp_path / "downloads"
    share.mkdir()
    nas_fs = NasFilesystem([RootSpec(share, source="share")], defaultFolder=share)
    hub = FlowHub(progressInterval=0.0)
    bridge = Bridge(hub, loop=asyncio.get_running_loop(), nasFs=nas_fs)
    bridge.start()
    try:
        # Initial FlowHub "update" state is populated
        initial = hub.getState("update")
        assert isinstance(initial, dict)
        assert initial["state"] == "idle"
        assert "canSelfUpdate" in initial

        # Inject deterministic fetcher on bridge._updateService
        async def fake_fetch(url: str):
            return {
                "app": {
                    "version": "9.9.9",
                    "releaseUrl": "https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases/tag/v9.9.9",
                    "fnos": {"url": "https://example.invalid/v9.fpk", "sha256": "a" * 64},
                }
            }

        bridge._updateService._fetchJsonFn = fake_fetch
        await bridge.call("checkUpdate")
        await asyncio.sleep(0.05)

        pushed = hub.getState("update")
        assert pushed["state"] == "available"
        assert pushed["latestVersion"] == "9.9.9"

        # applyUpdate returns False when not READY
        assert await bridge.call("applyUpdate") is False
    finally:
        await bridge.astop()


def test_update_service_has_no_forbidden_punctuation() -> None:
    src = Path("server/update_service.py").read_text(encoding="utf-8")
    for ch in ("「", "」", "『", "』", "·", "•", "‧", "・", "—"):
        assert ch not in src, f"Forbidden char {ch!r} found in server/update_service.py"
