"""End-to-end verification tests for desktop-pack/fnos_pack (isolated GD3 PySide6 subprocesses).

Subprocess isolation guarantees:
1. Zero PySide6 / qfluentwidgets leakage into the main pytest process (preserving test_zero_pyside6_runtime_import).
2. Clean separation between desktop GD3 `app/` (`.upstream/Ghost-Downloader-3`) and headless fnOS `server/vendor_engine/app/`.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
from aiohttp.test_utils import TestServer

from server.flow_hub import FlowHub
from server.main import create_peer_app
from server.nas_fs import NasFilesystem, RootSpec

REPO_ROOT = Path(__file__).resolve().parent.parent
UPSTREAM_GD3 = REPO_ROOT / ".upstream" / "Ghost-Downloader-3"
PACK_DIR = REPO_ROOT / "desktop-pack" / "fnos_pack"
LIVE_FNOS_HOST = os.environ.get("FNOS_LIVE_HOST", "").strip()
LIVE_FNOS_PORT = int(os.environ.get("FNOS_LIVE_PORT", "14371"))


def _run_gd3_subprocess(script: str, extra_env: dict[str, str] | None = None, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    if not UPSTREAM_GD3.is_dir():
        pytest.skip(f"Upstream GD3 desktop source not found at {UPSTREAM_GD3}")
    env = os.environ.copy()
    env["QT_QPA_PLATFORM"] = "offscreen"
    env["PYTHONPATH"] = str(UPSTREAM_GD3)
    env["PYTHONUTF8"] = "1"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
    )


def test_fnos_pack_manifest_load_and_headless_qt_ui() -> None:
    """Verify GD3 PackManifest.fromDir + loadManifest and headless Qt UI widgets."""
    script = f"""
    import sys
    from pathlib import Path
    from PySide6.QtWidgets import QApplication, QWidget
    from qfluentwidgets import FluentIcon, NavigationInterface, NavigationItemPosition

    from app.models.pack import PackManifest
    from app.loader import loadManifest

    app = QApplication.instance() or QApplication(sys.argv)

    pack_dir = Path({str(PACK_DIR)!r})
    manifest = PackManifest.fromDir(pack_dir)
    assert manifest is not None

    pack = loadManifest(manifest)
    assert type(pack).__name__ == "FnosPack"
    assert pack.packId == "fnos_pack"
    assert pack.client is not None

    # 1. NasSettingPage smoke
    from fnos_pack.setting_page import NasSettingPage
    setting_page = NasSettingPage(pack)
    assert setting_page is not None

    # 2. NasDraftCard smoke with video quality/audio/danmaku/cover controls
    from fnos_pack.draft_panel import NasDraftCard
    draft_item = {{
        "url": "https://www.bilibili.com/video/BV1xx411c7mD",
        "name": "测试视频.mp4",
        "fileSize": 38168166,
        "isParsing": False,
        "packId": "bili",
        "packFields": {{
            "coverUrl": "./api/media/demo",
            "controls": [
                {{"id": "video", "title": "视频", "value": "80-7", "options": [{{"key": "80-7", "label": "1080P"}}, {{"key": "64-7", "label": "720P"}}], "isOptional": True}},
                {{"id": "audio", "title": "音频", "value": "30280", "options": [{{"key": "30280", "label": "192K"}}], "isOptional": True}},
                {{"id": "danmaku", "title": "弹幕", "value": "xml", "options": [{{"key": "xml", "label": "XML"}}], "isOptional": True}},
                {{"id": "cover", "title": "封面", "value": "1", "isToggle": True, "isOptional": True}},
            ],
        }},
    }}
    draft_card = NasDraftCard(draft_item, loadCover=lambda u, cb: None)
    assert draft_card is not None

    # 3. NasTaskCard smoke: NasBadgeWidget mounted after nameLabel, local buttons hidden, action forwarded
    from fnos_pack.task import NasTask
    from fnos_pack.task_card import NasBadgeWidget, NasTaskCard

    nas_task = NasTask.fromRemoteDict({{
        "id": "r1",
        "name": "ubuntu-24.04.iso",
        "url": "https://example.com/ubuntu.iso",
        "status": "running",
        "fileSize": 1000,
        "receivedBytes": 400,
        "speed": 50,
        "outputFolder": "/vol1/@appshare/GhostDownloader/downloads",
        "canPause": True,
    }}, nasHost="192.168.1.10", nasHostname="fnos-test")

    calls = []
    class FakeTaskService:
        def pause(self, tid): calls.append(("pause", tid))
        def start(self, tid): calls.append(("start", tid))
        def delete(self, tid, deleteFile=False): calls.append(("delete", tid, deleteFile))
        def redownload(self, tid): calls.append(("redownload", tid))
        def checksumProgress(self, tid): return None

    class FakeFeatureService:
        def packById(self, pid): return pack if pid == "fnos_pack" else None
        def taskCardExtra(self, *a, **kw): return None

    from app.signal import Signal as GdSignal

    class FakeCategoryService:
        categoriesChanged = GdSignal()
        def categories(self): return []
        def categoryById(self, cid): return None
        def categoryForTask(self, task): return None

    card = NasTaskCard(nas_task, FakeTaskService(), FakeFeatureService(), FakeCategoryService())
    assert isinstance(card.nasBadge, NasBadgeWidget)
    assert card.nasBadge.parent() is card
    # Verify local-only buttons (if present on TaskCard) are hidden
    for attr in ("openFileButton", "openFolderButton", "folderButton", "fileButton"):
        btn = getattr(card, attr, None)
        if btn is not None:
            assert btn.isHidden(), f"{{attr}} should be hidden on NasTaskCard"

    # 4. WindowHook smoke: BOTTOM index 0 is "NAS 设置" right above SettingPage AND clicking it opens NasSettingPage
    from fnos_pack.window_hook import WindowHook

    opened_pages = []
    class MainWindow(QWidget):
        def __init__(self):
            super().__init__()
            self.navigationInterface = NavigationInterface(self, showMenuButton=False, showReturnButton=False)
            self.navigationInterface.addItem(
                routeKey="SettingPage",
                icon=FluentIcon.SETTING,
                text="设置",
                position=NavigationItemPosition.BOTTOM,
            )
        def _showPage(self, routeKey, factory):
            page = factory()
            opened_pages.append((routeKey, type(page).__name__))

    mw = MainWindow()
    hook = WindowHook(pack)
    hook._attachMainWindow(mw)

    bottom_layout = mw.navigationInterface.panel.bottomLayout
    assert mw.navigationInterface.widget(WindowHook.ROUTE_KEY) is not None
    nas_widget = mw.navigationInterface.widget(WindowHook.ROUTE_KEY)
    setting_widget = mw.navigationInterface.widget("SettingPage")
    nas_idx = bottom_layout.indexOf(nas_widget)
    setting_idx = bottom_layout.indexOf(setting_widget)
    assert nas_idx == 0 and nas_idx < setting_idx, (nas_idx, setting_idx)
    # Simulate real user click on sidebar button (emits clicked(bool))
    nas_widget.click()
    assert opened_pages == [(WindowHook.ROUTE_KEY, "NasSettingPage")], opened_pages
    hook.uninstall()
    # Verify zero websockets third-party import in client.py (Nuitka-safe stdlib WS)
    client_src = (pack_dir / "client.py").read_text(encoding="utf-8")
    assert "import websockets" not in client_src
    print("HEADLESS_QT_SMOKE_OK")
    """
    res = _run_gd3_subprocess(script)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "HEADLESS_QT_SMOKE_OK" in res.stdout


class _FakePeerBridge:
    """Minimal in-memory Bridge implementing Peer Link RPC & draftRemote isolation for E2E testing."""

    version = "4.7.0"
    isReady = True

    def __init__(self, hub: FlowHub, download_dir: Path, token: str) -> None:
        self._hub = hub
        self._download_dir = str(download_dir)
        self._token = token
        self._tasks: dict[str, dict[str, Any]] = {}
        self._draft_remote: dict[str, Any] = {"items": [], "outputFolder": self._download_dir}
        self._draft_main: dict[str, Any] = {"items": [{"url": "https://main-only.example/a.bin"}], "outputFolder": self._download_dir}
        self._hub.setState("tasks", [])
        self._hub.setState("draftRemote", self._draft_remote)
        self._hub.setState("draftState", self._draft_main)

    async def requestPeerPair(self, clientName: str, version: str, remote: str) -> dict[str, Any]:
        return {"approved": True, "token": self._token, "hostname": "fnos-e2e", "version": self.version}

    async def call(self, name: str, *args: Any) -> Any:
        if name == "parse":
            urls, *rest = args
            draft_id = rest[0] if rest else "main"
            assert draft_id == "remote", f"Expected isolated remote draftId, got {draft_id!r}"
            items = [{
                "url": u,
                "name": "demo-video.mp4",
                "fileSize": 1048576,
                "isParsing": False,
                "packId": "bili",
                "outputFolder": self._download_dir,
                "packFields": {
                    "controls": [
                        {"id": "video", "title": "视频", "value": "80-7", "options": [{"key": "80-7", "label": "1080P"}, {"key": "64-7", "label": "720P"}]},
                    ]
                },
            } for u in (urls if isinstance(urls, list) else [urls])]
            self._draft_remote = {"items": items, "outputFolder": self._download_dir}
            self._hub.setState("draftRemote", self._draft_remote)
            return self._draft_remote

        if name == "setDraft":
            # Signature: (url, op, *rest) or (draftId, url, op, *rest)
            if args[0] == "remote":
                _, url, op, *rest = args
            else:
                url, op, *rest = args
            for it in self._draft_remote["items"]:
                if it["url"] == url and op == "setControl":
                    cid, val = rest[0], rest[1]
                    for c in it["packFields"]["controls"]:
                        if c["id"] == cid:
                            c["value"] = val
            self._hub.setState("draftRemote", self._draft_remote)
            return None

        if name == "setDraftOutputFolder":
            folder = args[1] if len(args) >= 2 and args[0] == "remote" else args[0]
            self._draft_remote["outputFolder"] = folder
            self._hub.setState("draftRemote", self._draft_remote)
            return None

        if name == "confirmDraft":
            for idx, it in enumerate(self._draft_remote["items"], start=1):
                tid = f"remote-t{idx}"
                self._tasks[tid] = {
                    "id": tid,
                    "name": it["name"],
                    "url": it["url"],
                    "status": "running",
                    "fileSize": it["fileSize"],
                    "receivedBytes": 1024,
                    "speed": 512,
                    "outputFolder": self._draft_remote["outputFolder"],
                    "canPause": True,
                }
            self._draft_remote = {"items": [], "outputFolder": self._download_dir}
            self._hub.setState("draftRemote", self._draft_remote)
            self._hub.setState("tasks", list(self._tasks.values()))
            return []

        if name == "clearDraft":
            self._draft_remote = {"items": [], "outputFolder": self._download_dir}
            self._hub.setState("draftRemote", self._draft_remote)
            return None

        if name == "pause":
            tid = args[0]
            if tid in self._tasks:
                self._tasks[tid]["status"] = "paused"
                self._hub.setState("tasks", list(self._tasks.values()))
            return None

        if name == "resume":
            tid = args[0]
            if tid in self._tasks:
                self._tasks[tid]["status"] = "running"
                self._hub.setState("tasks", list(self._tasks.values()))
            return None

        if name in {"delete", "remove"}:
            raw = args[0]
            try:
                ids = json.loads(raw) if isinstance(raw, str) and raw.startswith("[") else [raw]
            except Exception:
                ids = [raw]
            for tid in ids:
                self._tasks.pop(str(tid), None)
            self._hub.setState("tasks", list(self._tasks.values()))
            return None

        if name == "tasks":
            return list(self._tasks.values())

        return None


@pytest.mark.asyncio
async def test_nas_client_e2e_against_real_peer_link_server(tmp_path: Path) -> None:
    """End-to-end: real server/main.py Peer Link site <-> real desktop NasClient."""
    from app.config.cfg import cfg

    downloads = tmp_path / "downloads"
    downloads.mkdir()
    token = "peer-e2e-secret-token"
    old_token = cfg.peerLinkToken.value
    old_port = cfg.peerLinkPort.value
    cfg.set(cfg.peerLinkToken, token, save=False)

    hub = FlowHub(progressInterval=0.0)
    nas_fs = NasFilesystem([RootSpec(path=downloads, source="share")], defaultFolder=downloads)
    bridge = _FakePeerBridge(hub, downloads, token)
    app = create_peer_app(bridge=bridge, flowHub=hub, nasFs=nas_fs)

    try:
        async with TestServer(app) as server:
            port = server.port
            cfg.set(cfg.peerLinkPort, port, save=False)

            script = f"""
            import asyncio, sys
            from pathlib import Path
            from PySide6.QtWidgets import QApplication
            from app.models.pack import PackManifest
            from app.loader import loadManifest

            app = QApplication.instance() or QApplication(sys.argv)
            pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
            client = pack.client
            from fnos_pack.client import _probeDiscoverHost

            async def run():
                # 1. /discover
                info = await _probeDiscoverHost("127.0.0.1", {port}, timeout=2.0)
                assert info is not None and info["host"] == "127.0.0.1" and info["port"] == {port}, info

                # 2. /api/peer/pair
                paired = await client.requestPair("127.0.0.1", {port}, clientName="pytest-pc", timeout=5.0)
                assert paired.get("approved") is True and paired.get("token") == {token!r}, paired

                # 3. WS /bridge state mirroring
                pack.config.updateConnection(host="127.0.0.1", port={port}, token=paired["token"], hostname=paired["hostname"])
                await client.connect()
                for _ in range(40):
                    if client.isConnected:
                        break
                    await asyncio.sleep(0.05)
                assert client.isConnected, f"Not connected: {{client.statusText}}"

                # 4. Roots check
                roots = await client.fetchRoots()
                assert roots.get("defaultRoot") == {str(downloads)!r}, roots

                # 5. parseUrls -> draftRemote -> setDraft -> confirmDraft
                await client.parseUrls(["https://www.bilibili.com/video/BV1test"])
                for _ in range(30):
                    if client.draftState.get("items"):
                        break
                    await asyncio.sleep(0.05)
                assert len(client.draftState["items"]) == 1

                await client.setDraft("https://www.bilibili.com/video/BV1test", "setControl", ("video", "64-7"))
                await asyncio.sleep(0.1)
                ctrl = client.draftState["items"][0]["packFields"]["controls"][0]
                assert ctrl["value"] == "64-7", ctrl

                await client.confirmDraft(autoStart=True)
                for _ in range(30):
                    if client.tasks:
                        break
                    await asyncio.sleep(0.05)
                assert len(client.tasks) == 1
                t = client.tasks[0]
                assert t.remoteId == "remote-t1" and t.taskId == f"nas:{{client.profileId}}:remote-t1" and t.status.name == "RUNNING"

                # 6. pause -> resume -> delete
                await client.pauseTask(t.remoteId)
                for _ in range(30):
                    if client.tasks and client.tasks[0].status.name == "PAUSED":
                        break
                    await asyncio.sleep(0.05)
                assert client.tasks[0].status.name == "PAUSED"

                await client.resumeTask(t.remoteId)
                for _ in range(30):
                    if client.tasks and client.tasks[0].status.name == "RUNNING":
                        break
                    await asyncio.sleep(0.05)
                assert client.tasks[0].status.name == "RUNNING"

                await client.deleteTask(t.remoteId)
                for _ in range(30):
                    if not client.tasks:
                        break
                    await asyncio.sleep(0.05)
                assert len(client.tasks) == 0

                await client.disconnect()
                print("PEER_LINK_E2E_OK")

            asyncio.run(run())
            """
            res = await asyncio.to_thread(_run_gd3_subprocess, script)
            assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
            assert "PEER_LINK_E2E_OK" in res.stdout
            # Verify main draftState was untouched by remote draft operations
            assert len(bridge._draft_main["items"]) == 1
    finally:
        cfg.set(cfg.peerLinkToken, old_token, save=False)
        cfg.set(cfg.peerLinkPort, old_port, save=False)


def test_nas_client_discover_live_fnos_vm() -> None:
    """Verify NasClient discovery probe recognizes a live fnOS Peer Link instance when FNOS_LIVE_HOST is set."""
    if not LIVE_FNOS_HOST:
        pytest.skip("FNOS_LIVE_HOST not set")
    script = f"""
    import asyncio, json, sys
    from pathlib import Path
    from PySide6.QtWidgets import QApplication
    from app.models.pack import PackManifest
    from app.loader import loadManifest

    app = QApplication.instance() or QApplication(sys.argv)
    loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
    from fnos_pack.client import _probeDiscoverHost

    async def run():
        info = await _probeDiscoverHost({LIVE_FNOS_HOST!r}, {LIVE_FNOS_PORT}, timeout=2.5)
        print("DISCOVER_RESULT:", json.dumps(info, ensure_ascii=False))
        assert info is not None, "Live fnOS VM did not respond on /discover"
        assert info.get("host") == {LIVE_FNOS_HOST!r}, info
        assert info.get("port") == {LIVE_FNOS_PORT}, info
        assert info.get("version") == "4.7.3", info

    asyncio.run(run())
    """
    res = _run_gd3_subprocess(script)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert LIVE_FNOS_HOST in res.stdout


def test_pc_nas_draft_dialog_zero_jump_and_font_parity() -> None:
    """Quantitative headless Qt regression: PC <-> NAS switching has 0px size delta & identical fonts/positions."""
    script = f"""
    import sys
    from pathlib import Path
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication, QWidget

    from app.loader import loadManifest
    from app.models.pack import PackManifest
    from app.signal import Signal as GdSignal
    from app.view.dialogs.task_draft import TaskDraftDialog

    app = QApplication.instance() or QApplication(sys.argv)
    pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
    from fnos_pack.draft_panel import NasDraftController

    class FakeDraft:
        parsingBusyChanged = GdSignal()
        parseSucceeded = GdSignal()
        parseFailed = GdSignal()
        itemsChanged = GdSignal()
        itemsCleared = GdSignal()
        def items(self): return []
        def urls(self): return []
        def taskByUrl(self, u): return None
        def errorByUrl(self, u): return None
        def failCount(self): return 0
        def canConfirm(self): return False
        def clear(self): pass
        def parse(self, urls): pass
        def refreshFailed(self): pass
        def setBaseOptions(self, opts): pass

    class FakeFeatureService:
        def fileTypes(self): return []
        def draftCard(self, *a, **kw): return None

    class FakeCategoryService:
        categoriesChanged = GdSignal()
        def categories(self): return []
        def categoryById(self, cid): return None

    parent = QWidget()
    parent.resize(1100, 760)
    dialog = TaskDraftDialog(FakeDraft(), FakeFeatureService(), FakeCategoryService(), parent=parent)
    ctrl = NasDraftController(pack, dialog, lambda: None)

    # Simulate connected NAS state
    pack.client._connected = True
    pack.client._defaultRoot = "/vol1/@appshare/GhostDownloader/downloads"
    pack.client._draftState = {{"items": [], "outputFolder": pack.client._defaultRoot, "subworkerCount": 16}}

    dialog.show()
    app.processEvents()

    def snapshot():
        app.processEvents()
        folder_card = dialog.optionGroup._cards[0]
        sub_card = dialog.optionGroup._cards[1]
        def label_sig(lbl):
            f = lbl.font()
            p = lbl.mapTo(dialog.widget, QPoint(0, 0))
            return (f.family(), f.pixelSize(), int(f.weight()), p.x(), p.y())
        return {{
            "size": (dialog.widget.width(), dialog.widget.height()),
            "header": label_sig(dialog.optionGroup.headerLabel),
            "folder": label_sig(folder_card.titleLabel),
            "subworker": label_sig(sub_card.titleLabel),
        }}

    ctrl._setMode("pc")
    pc1 = snapshot()
    ctrl._setMode("nas")
    nas = snapshot()
    ctrl._setMode("pc")
    pc2 = snapshot()

    assert pc1["size"] == nas["size"] == pc2["size"], (pc1["size"], nas["size"], pc2["size"])
    assert pc1["header"] == nas["header"] == pc2["header"], (pc1["header"], nas["header"], pc2["header"])
    assert pc1["folder"] == nas["folder"] == pc2["folder"], (pc1["folder"], nas["folder"], pc2["folder"])
    assert pc1["subworker"] == nas["subworker"] == pc2["subworker"], (pc1["subworker"], nas["subworker"], pc2["subworker"])

    # #340 regression: SubworkerCountCard valueLabel & slider geometry must match pure native TaskDraftDialog
    native_dialog = TaskDraftDialog(FakeDraft(), FakeFeatureService(), FakeCategoryService(), parent=parent)
    native_dialog.show()
    app.processEvents()
    native_sub = native_dialog.optionGroup._cards[1]
    hooked_sub = dialog.optionGroup._cards[1]
    assert hooked_sub.valueLabel.geometry() == native_sub.valueLabel.geometry(), (
        hooked_sub.valueLabel.geometry(), native_sub.valueLabel.geometry()
    )
    assert hooked_sub.slider.geometry() == native_sub.slider.geometry(), (
        hooked_sub.slider.geometry(), native_sub.slider.geometry()
    )

    # #341 regression: PC card added to draftGroup must be immediately hidden & detached on PC -> NAS switch
    from PySide6.QtWidgets import QLabel
    old_pc_card = QLabel("Old PC Card", dialog.draftGroup.scrollWidget)
    old_pc_card.setFixedHeight(35)
    dialog.draftGroup.addCard("https://example.com/old.mp4", old_pc_card)
    app.processEvents()
    ctrl._setMode("nas")
    assert not old_pc_card.isVisible(), "Old PC card remained visible after switching to NAS"
    assert old_pc_card.parent() is None, "Old PC card remained attached after switching to NAS"
    print("QUANTITATIVE_PARITY_VERIFIED:", pc1["size"])
    """
    res = _run_gd3_subprocess(script)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "QUANTITATIVE_PARITY_VERIFIED:" in res.stdout


def test_nas_setting_page_native_layout_and_runtimes() -> None:
    """Verify native GD3 SettingPage skeleton (SettingGroupNav, search, zero floating cards, runtime states, no vv)."""
    script = f"""
    import sys
    from pathlib import Path
    from PySide6.QtWidgets import QApplication

    from app.loader import loadManifest
    from app.models.pack import PackManifest
    from app.view.components.setting_card_group import CollapsibleSettingCardGroup, SettingGroupNav

    app = QApplication.instance() or QApplication(sys.argv)
    pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
    from fnos_pack.setting_page import NasSettingPage

    page = NasSettingPage(pack)
    assert isinstance(page.groupNav, SettingGroupNav)
    assert bool(getattr(page, "searchPlaceholder", ""))

    # Verify zero floating non-group widgets inside vBoxLayout (only CollapsibleSettingCardGroup or EmptyStatusWidget)
    for i in range(page.vBoxLayout.count()):
        item = page.vBoxLayout.itemAt(i)
        w = item.widget() if item is not None else None
        if w is not None:
            assert isinstance(w, CollapsibleSettingCardGroup) or type(w).__name__ == "EmptyStatusWidget", type(w)

    # Feed installed (v0.2.0), pending (not installed), and installing (42%) runtimes
    pack.client._connected = True
    sample_runtimes = [
        {{
            "id": "ed2k_pack.config.KelpieRuntime",
            "name": "Kelpie",
            "title": "eD2k / eMule",
            "description": "支持电驴协议",
            "icon": "BOOK_SHELF",
            "canInstall": True,
            "isInstalled": True,
            "isAppManaged": True,
            "hasUpdate": False,
            "isBusy": False,
            "isInstalling": False,
            "progress": 0,
            "version": "v0.2.0",
            "detail": "",
            "latestVersion": "v0.2.0",
            "error": None,
        }},
        {{
            "id": "yt_dlp_pack.config.YouTubeRuntime",
            "name": "yt-dlp",
            "title": "YouTube 下载",
            "description": "支持数百个视频网站",
            "icon": "GLOBE",
            "canInstall": True,
            "isInstalled": False,
            "isAppManaged": False,
            "hasUpdate": False,
            "isBusy": False,
            "isInstalling": False,
            "progress": 0,
            "version": "",
            "detail": "",
            "latestVersion": "2026.12.22",
            "error": None,
        }},
        {{
            "id": "ffmpeg_pack.config.FFmpegRuntime",
            "name": "FFmpeg",
            "title": "视频合并",
            "description": "合并音视频轨道",
            "icon": "VIDEO",
            "canInstall": True,
            "isInstalled": False,
            "isAppManaged": False,
            "hasUpdate": False,
            "isBusy": True,
            "isInstalling": True,
            "progress": 42,
            "version": "",
            "detail": "",
            "latestVersion": "8.1.2.2",
            "error": None,
        }},
    ]
    pack.client.runtimesChanged.emit(sample_runtimes)
    app.processEvents()

    # Collect all card texts in runtimesGroup and verify no "vv0.2.0", and installed/pending/installing texts present
    from qfluentwidgets import SettingCard
    texts = []
    for card in page.runtimesGroup.findChildren(SettingCard):
        t = getattr(card, "titleLabel", None)
        c = getattr(card, "contentLabel", None)
        if t is not None:
            texts.append(t.text())
        if c is not None:
            texts.append(c.text())
    joined = "\\n".join(texts)
    assert "vv0.2.0" not in joined, joined
    assert "v0.2.0" in joined, joined
    assert "Kelpie" in joined and "yt-dlp" in joined and "FFmpeg" in joined, joined
    assert "未安装" in joined, joined
    assert "42%" in joined, joined

    # Search filter smoke
    page.setSearchText("yt-dlp")
    page.setSearchText("__nonexistent_xyz__")
    page.setSearchText("")

    # Bottom-scroll sync: scrolling to bottom must highlight the last visible group ("NAS 运行组件")
    page.resize(900, 420)
    page.show()
    app.processEvents()
    page.groupNav.refresh()
    app.processEvents()
    sb = page.scrollArea.verticalScrollBar()
    if sb.maximum() > 0:
        sb.setValue(sb.maximum())
        app.processEvents()
        rows = page.groupNav._rows
        active_texts = [r.text() for r in rows if r.isVisible() and r.isChecked()]
        assert active_texts and "外部运行时" in active_texts[-1], (active_texts, [r.text() for r in rows if r.isVisible()])
    print("NATIVE_SETTING_PAGE_REGRESSION_OK")
    """
    res = _run_gd3_subprocess(script)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "NATIVE_SETTING_PAGE_REGRESSION_OK" in res.stdout


@pytest.mark.asyncio
async def test_fnos_pack_restart_persistence_and_auto_connect(tmp_path: Path) -> None:
    """Regression (#568): saveServers with empty lastFolder persists to UserConfig.json,
    and cold restart (loadManifest -> cfg.load -> activate) restores servers & auto-connects."""
    from aiohttp.test_utils import TestServer
    from app.config.cfg import cfg
    from server.flow_hub import FlowHub
    from server.main import create_peer_app
    from server.nas_fs import NasFilesystem, RootSpec

    downloads = tmp_path / "downloads"
    downloads.mkdir()
    cfg_file = tmp_path / "UserConfig.json"
    token = "restart-persist-token-999"

    old_token = cfg.peerLinkToken.value
    old_port = cfg.peerLinkPort.value
    cfg.set(cfg.peerLinkToken, token, save=False)

    hub = FlowHub(progressInterval=0.0)
    nas_fs = NasFilesystem([RootSpec(path=downloads, source="share")], defaultFolder=downloads)
    bridge = _FakePeerBridge(hub, downloads, token)
    app = create_peer_app(bridge=bridge, flowHub=hub, nasFs=nas_fs)

    try:
        async with TestServer(app) as server:
            port = server.port
            cfg.set(cfg.peerLinkPort, port, save=False)

            # Phase 1: Save server with lastFolder="" (previously skipped cfg.save())
            script_save = f"""
            import json, sys
            from pathlib import Path
            from PySide6.QtWidgets import QApplication
            from app.config.cfg import cfg as gd_cfg
            from app.models.pack import PackManifest
            from app.loader import loadManifest

            app = QApplication.instance() or QApplication(sys.argv)
            cfg_path = Path({str(cfg_file)!r})
            gd_cfg.file = cfg_path
            pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
            from fnos_pack.config import ServerProfile

            prof = ServerProfile(
                id="srv_auto",
                name="AutoNAS",
                url="http://127.0.0.1:{port}",
                token={token!r},
                platform="fnos",
                autoConnect=True,
                lastFolder="",
            )
            pack.cluster.addServer(prof, select=True)
            if "srv_default" in [p.id for p in pack.cluster.profiles]:
                pack.cluster.removeServer("srv_default")

            assert cfg_path.exists(), "UserConfig.json was never written!"
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            fnos_sec = raw.get("Fnos", {{}})
            saved_json = fnos_sec.get("ServersJson", "")
            assert "srv_auto" in saved_json and {token!r} in saved_json, raw
            assert fnos_sec.get("ActiveServerId") == "srv_auto", raw
            print("PHASE1_SAVE_OK")
            """
            res1 = await asyncio.to_thread(_run_gd3_subprocess, script_save)
            assert res1.returncode == 0, f"PHASE1 STDOUT:\n{res1.stdout}\nSTDERR:\n{res1.stderr}"
            assert "PHASE1_SAVE_OK" in res1.stdout

            # Phase 2: Cold restart in strict GD3 order: loadManifest -> cfg.load -> CoroutineRunner(activate)
            script_restart = f"""
            import asyncio, sys, time
            from pathlib import Path
            from PySide6.QtCore import QObject, Signal
            from PySide6.QtWidgets import QApplication
            from app.config.cfg import cfg as gd_cfg
            from app.models.pack import PackManifest
            from app.loader import loadManifest
            from app.services.coroutine_runner import CoroutineRunner

            app = QApplication.instance() or QApplication(sys.argv)
            cfg_path = Path({str(cfg_file)!r})

            class _QtDispatcher(QObject):
                sig = Signal(object)
                def __init__(self):
                    super().__init__()
                    self.sig.connect(lambda fn: fn())

            disp = _QtDispatcher()
            bg_loop = asyncio.new_event_loop()
            runner = CoroutineRunner(lambda fn: disp.sig.emit(fn), loop=bg_loop)

            # 1. loadManifest runs BEFORE PackConfig.load() in GD3 FeatureService.load()
            svc = type("Svc", (), {{"coroutineRunner": runner}})()
            pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})), services=svc)
            # 2. PackConfig.load() deserializes UserConfig.json onto gd_cfg
            gd_cfg.load(cfg_path)

            runner.start()
            try:
                fut = asyncio.run_coroutine_threadsafe(pack.activate(), bg_loop)
                deadline = time.monotonic() + 8.0
                while not fut.done() and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.02)
                fut.result(timeout=2.0)

                ids = [p.id for p in pack.cluster.profiles]
                assert ids == ["srv_auto"], f"Expected ['srv_auto'], got {{ids}}"
                assert pack.cluster.activeServerId == "srv_auto", pack.cluster.activeServerId
                client = pack.cluster.clientById("srv_auto")
                assert client is not None

                deadline = time.monotonic() + 8.0
                while not client.isConnected and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.05)
                assert client.isConnected, f"Auto-connect failed after restart: {{client.statusText}}"

                deact = asyncio.run_coroutine_threadsafe(pack.deactivate(), bg_loop)
                while not deact.done():
                    app.processEvents()
                    time.sleep(0.02)
                deact.result(timeout=2.0)
                print("PHASE2_RESTART_AUTOCONNECT_OK")
            finally:
                runner.stop()
            """
            res2 = await asyncio.to_thread(_run_gd3_subprocess, script_restart)
            assert res2.returncode == 0, f"PHASE2 STDOUT:\n{res2.stdout}\nSTDERR:\n{res2.stderr}"
            assert "PHASE2_RESTART_AUTOCONNECT_OK" in res2.stdout
    finally:
        cfg.set(cfg.peerLinkToken, old_token, save=False)
        cfg.set(cfg.peerLinkPort, old_port, save=False)


def test_fnos_pack_error_detail_interpolation_and_retry_rpc() -> None:
    """Regression (#574): _formatRemoteError interpolates {detail} and _onRetryUrl calls refreshDraft."""
    script = f"""
    import asyncio, sys
    from pathlib import Path
    from PySide6.QtWidgets import QApplication
    from app.models.pack import PackManifest
    from app.loader import loadManifest

    app = QApplication.instance() or QApplication(sys.argv)
    pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
    from fnos_pack.draft_panel import _formatRemoteError, NasDraftController

    # 1. detail placeholder interpolation
    rendered = _formatRemoteError({{"message": "发生了意外错误：{{detail}}", "params": {{"detail": "Connection refused"}}}})
    assert "Connection refused" in rendered and "{{detail}}" not in rendered, rendered

    # Missing params fallback must never leak raw {{detail}}
    rendered_missing = _formatRemoteError({{"message": "发生了意外错误: {{detail}}", "params": {{}}}})
    assert "{{detail}}" not in rendered_missing, rendered_missing

    # 2. _onRetryUrl calls refreshDraft(url, "remote")
    calls = []
    coros = []
    class _StubClient:
        isConnected = True
        async def rpc(self, method, *args):
            calls.append((method, args))
            return None
        def runAsync(self, coro, **kwargs):
            coros.append(coro)

    from types import SimpleNamespace
    stub = SimpleNamespace(
        _client=_StubClient(),
        _dialog=SimpleNamespace(progressBar=SimpleNamespace(show=lambda: None)),
        _onNasParseFailed=lambda e: None,
    )

    async def _run():
        NasDraftController._onRetryUrl(stub, "https://gitb.com/demo")
        assert len(coros) == 1
        await coros[0]

    asyncio.run(_run())
    assert calls == [("refreshDraft", ("https://gitb.com/demo", "remote"))], calls
    print("ERROR_INTERP_AND_RETRY_RPC_OK")
    """
    res = _run_gd3_subprocess(script)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "ERROR_INTERP_AND_RETRY_RPC_OK" in res.stdout


def test_fnos_pack_and_webui_no_ai_punctuation() -> None:
    """Regression (#585/#590): ensure zero banned AI punctuation across desktop-pack, web/src, README, fpk/manifest."""
    import re

    banned = re.compile(r"[「」『』·•‧・—]")
    targets = (
        list(PACK_DIR.rglob("*"))
        + list((REPO_ROOT / "web" / "src").rglob("*"))
        + [REPO_ROOT / "README.md", REPO_ROOT / "fpk" / "manifest"]
    )
    hits: list[str] = []
    for p in targets:
        if not p.is_file() or p.suffix.lower() in {".png", ".jpg", ".jpeg", ".ico", ".svg", ".pyc"}:
            continue
        for lineno, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
            if banned.search(line):
                hits.append(f"{p.relative_to(REPO_ROOT)}:{lineno}: {line.strip()[:80]}")
    assert not hits, "Banned punctuation found:\n" + "\n".join(hits[:15])


def test_fnos_pack_connection_failure_infobar_per_server() -> None:
    """Regression (#593): each failed server pops its own native bottom-right InfoBar once,
    skips manual disconnect, auto-closes on reconnect, and '前往设置' switches active server."""
    script = f"""
    import sys
    from pathlib import Path
    from PySide6.QtWidgets import QApplication, QWidget
    from qfluentwidgets import FluentIcon, NavigationInterface, NavigationItemPosition, PushButton

    from app.models.pack import PackManifest
    from app.loader import loadManifest

    app = QApplication.instance() or QApplication(sys.argv)
    pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
    from fnos_pack.config import ServerProfile
    from fnos_pack.window_hook import WindowHook

    # Set up 2 remembered servers
    p1 = ServerProfile(id="srv_fnos", name="客厅 fnOS", url="http://192.168.1.10:14371", token="tok1", autoConnect=True)
    p2 = ServerProfile(id="srv_docker", name="群晖 Docker", url="http://192.168.1.20:8080", token="tok2", autoConnect=False)
    pack.cluster.addServer(p1, select=True)
    pack.cluster.addServer(p2, select=False)
    if "srv_default" in [p.id for p in pack.cluster.profiles]:
        pack.cluster.removeServer("srv_default")

    opened = []
    class MainWindow(QWidget):
        def __init__(self):
            super().__init__()
            self.resize(1000, 700)
            self.navigationInterface = NavigationInterface(self, showMenuButton=False, showReturnButton=False)
            self.navigationInterface.addItem(
                routeKey="SettingPage",
                icon=FluentIcon.SETTING,
                text="设置",
                position=NavigationItemPosition.BOTTOM,
            )
            self.stackedWidget = QWidget(self)
        def _showPage(self, routeKey, factory):
            opened.append((routeKey, pack.cluster.activeServerId))

    mw = MainWindow()
    mw.show()
    app.processEvents()

    hook = WindowHook(pack)
    hook._attachMainWindow(mw)

    # 1. Both servers fail -> 2 independent InfoBars, countdown stripped
    pack.cluster.connectionChanged.emit("srv_fnos", False, "无法连接到 192.168.1.10:14371 (连接超时)，3s 后重试")
    pack.cluster.connectionChanged.emit("srv_docker", False, "配对令牌无效，请重新配对或更新令牌")
    app.processEvents()

    assert set(hook._failedBars.keys()) == {{"srv_fnos", "srv_docker"}}, hook._failedBars.keys()
    bar1 = hook._failedBars["srv_fnos"]
    bar2 = hook._failedBars["srv_docker"]
    assert bar1.title == "客厅 fnOS 自动连接失败", bar1.title
    assert "3s 后重试" not in bar1.content and "连接超时" in bar1.content, bar1.content
    assert bar2.title == "群晖 Docker 连接失败", bar2.title
    assert "配对令牌无效" in bar2.content, bar2.content

    # 2. Repeated backoff failure on srv_fnos must NOT spam a second InfoBar
    pack.cluster.connectionChanged.emit("srv_fnos", False, "无法连接到 192.168.1.10:14371 (连接超时)，10s 后重试")
    app.processEvents()
    assert hook._failedBars["srv_fnos"] is bar1

    # 3. Reconnect success on srv_fnos auto-closes bar1 while keeping bar2
    pack.cluster.connectionChanged.emit("srv_fnos", True, "已连接 客厅 fnOS")
    app.processEvents()
    assert "srv_fnos" not in hook._failedBars and "srv_docker" in hook._failedBars

    # 4. Manual disconnect must NOT pop an InfoBar
    pack.cluster.connectionChanged.emit("srv_fnos", False, "已断开连接")
    app.processEvents()
    assert "srv_fnos" not in hook._failedBars

    # 5. Clicking '前往设置' on bar2 switches active server to srv_docker and opens NasSettingPage
    settings_btns = [b for b in bar2.findChildren(PushButton) if b.text() == "前往设置"]
    assert len(settings_btns) == 1, [b.text() for b in bar2.findChildren(PushButton)]
    settings_btns[0].click()
    app.processEvents()
    assert opened == [(WindowHook.ROUTE_KEY, "srv_docker")], opened

    # 6. Modal z-order: InfoBar popped while a modal overlay (with windowMask) is visible must stack under it
    modal = QWidget(mw)
    modal.windowMask = QWidget(modal)
    modal.resize(mw.size())
    modal.show()
    app.processEvents()
    pack.cluster.connectionChanged.emit("srv_fnos", False, "无法连接到 192.168.1.10:14371 (连接超时)")
    app.processEvents()
    bar_under = hook._failedBars.get("srv_fnos")
    assert bar_under is not None
    kids = mw.children()
    assert kids.index(bar_under) < kids.index(modal), (kids.index(bar_under), kids.index(modal))

    hook.uninstall()
    print("FAILURE_INFOBAR_REGRESSION_OK")
    """
    res = _run_gd3_subprocess(script)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "FAILURE_INFOBAR_REGRESSION_OK" in res.stdout


def test_fnos_pack_market_manifest_and_no_self_updater(tmp_path: Path) -> None:
    """Verify fnos_pack delegates updates to Ghost-Downloader-Market (no self-updater)
    and conforms to Ghost-Downloader-Market manifest & zip conventions."""
    import tomllib
    import zipfile
    from scripts.build_desktop_pack import buildDesktopPack

    # 1. Self-updater module must be removed per Ghost-Downloader-Market policy
    assert not (PACK_DIR / "updater.py").exists()

    # 2. manifest.toml must contain complete Ghost-Downloader-Market metadata
    manifest_data = tomllib.loads((PACK_DIR / "manifest.toml").read_text(encoding="utf-8"))
    pack_meta = manifest_data.get("pack")
    assert isinstance(pack_meta, dict)
    assert pack_meta["id"] == "fnos_pack"
    assert pack_meta["name"]
    assert pack_meta["author"] == "SaKuraSamui"
    assert pack_meta["summary"]
    assert pack_meta["entry"] == "pack.py"
    assert pack_meta["class"] == "FnosPack"
    assert pack_meta["version"]
    assert pack_meta["gdMinVersion"]
    assert isinstance(pack_meta["dependencies"], list)
    assert isinstance(pack_meta["tags"], list) and len(pack_meta["tags"]) >= 1
    assert pack_meta["homepage"].startswith("https://github.com/")

    # 3. Packaged zip contains manifest.toml & pack.py, and excludes updater.py
    built_zip = buildDesktopPack(PACK_DIR, tmp_path / "fnos_pack.zip")
    with zipfile.ZipFile(built_zip) as zf:
        names = set(zf.namelist())
    assert "manifest.toml" in names
    assert "pack.py" in names
    assert "updater.py" not in names

    # 4. Runtime FnosPack, WindowHook, and NasSettingPage expose no self-updater
    script = f"""
    import sys
    from pathlib import Path
    from PySide6.QtWidgets import QApplication
    from app.models.pack import PackManifest
    from app.loader import loadManifest

    app = QApplication.instance() or QApplication(sys.argv)
    pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))
    from fnos_pack.window_hook import WindowHook
    from fnos_pack.setting_page import NasSettingPage

    assert not hasattr(pack, "updater"), "FnosPack should not expose self-updater"
    hook = WindowHook(pack)
    assert not hasattr(hook, "_maybeCheckPackUpdate")
    page = NasSettingPage(pack)
    assert not hasattr(page, "updateGroup")
    assert not hasattr(page, "updateCard")
    print("MARKET_COMPLIANT_NO_SELF_UPDATER_OK")
    """
    res = _run_gd3_subprocess(script)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "MARKET_COMPLIANT_NO_SELF_UPDATER_OK" in res.stdout


def test_fnos_pack_perf_optimizations_batch1_and_batch3() -> None:
    """Verify Batch 1 (P1-P5) and Batch 3 (P6) desktop-pack performance optimizations."""
    script = f"""
    import asyncio, inspect, sys, time
    from pathlib import Path
    from PySide6.QtWidgets import QApplication, QWidget

    from app.loader import loadManifest
    from app.models.pack import PackManifest
    from app.signal import Signal as GdSignal
    from app.view.cards.draft_cards import FailedDraftCard
    from app.view.dialogs.task_draft import TaskDraftDialog

    app = QApplication.instance() or QApplication(sys.argv)
    pack = loadManifest(PackManifest.fromDir(Path({str(PACK_DIR)!r})))

    import fnos_pack.client as client_mod
    from fnos_pack.client import (
        detectLocalPlayers,
        discoverServers,
        invalidateLocalPlayersCache,
    )
    from fnos_pack.draft_panel import NasDraftCard, NasDraftController
    import fnos_pack.draft_panel as draft_mod
    from fnos_pack.task import NasTask
    from fnos_pack.task_card import NasTaskCard

    # 0. Version fallback updated to 4.7.3
    client_src = Path({str(PACK_DIR / "client.py")!r}).read_text(encoding="utf-8")
    assert 'return "4.7.3"' in client_src and 'return "4.7.1"' not in client_src

    # P1. detectLocalPlayers 60s TTL cache + invalidation
    invalidateLocalPlayersCache()
    orig_vendor = client_mod._winVendorRegistryPaths
    orig_app_path = client_mod._winAppPathLookup
    scan_calls = [0]
    def counting_vendor():
        scan_calls[0] += 1
        return []
    client_mod._winVendorRegistryPaths = counting_vendor
    client_mod._winAppPathLookup = lambda exe: None
    try:
        r1 = detectLocalPlayers("")
        r2 = detectLocalPlayers("")
        if sys.platform == "win32":
            assert scan_calls[0] == 1, f"Expected 1 scan with cache hit, got {{scan_calls[0]}}"
        r1.append({{"name": "mutated", "path": "x"}})
        assert len(detectLocalPlayers("")) == len(r2), "Cache must return defensive copy"
        invalidateLocalPlayersCache()
        detectLocalPlayers("")
        if sys.platform == "win32":
            assert scan_calls[0] == 2, f"Expected rescan after invalidation, got {{scan_calls[0]}}"
    finally:
        client_mod._winVendorRegistryPaths = orig_vendor
        client_mod._winAppPathLookup = orig_app_path
        invalidateLocalPlayersCache()

    # P2. _applyTaskProgress skips unchanged tasks
    client = pack.client
    progress_emissions = []
    client.taskProgressChanged.connect(lambda tasks: progress_emissions.append(list(tasks)))
    client._applyTasksSnapshot([{{
        "id": "p2-1",
        "name": "file.bin",
        "url": "https://example.com/file.bin",
        "status": "running",
        "fileSize": 1000,
        "received": 250,
        "progress": 25.0,
        "speed": 100.0,
    }}])
    # Unchanged progress tick must NOT emit taskProgressChanged
    client._applyTaskProgress({{"p2-1": {{"id": "p2-1", "progress": 25.0, "speed": 100.0, "received": 250, "fileSize": 1000, "status": "running"}}}})
    app.processEvents()
    assert len(progress_emissions) == 0, f"Unchanged tick should not emit, got {{progress_emissions}}"
    # Changed progress tick MUST emit
    client._applyTaskProgress({{"p2-1": {{"id": "p2-1", "progress": 50.0, "speed": 120.0, "received": 500, "fileSize": 1000, "status": "running"}}}})
    app.processEvents()
    assert len(progress_emissions) == 1 and len(progress_emissions[0]) == 1

    # P3. NasTaskCard._refreshNasBadge caches _lastBadgeKey
    class FakeTaskService:
        def checksumProgress(self, tid): return None
    class FakeFeatureService:
        def packById(self, pid): return pack if pid == "fnos_pack" else None
        def taskCardExtra(self, *a, **kw): return None
    class FakeCategoryService:
        categoriesChanged = GdSignal()
        def categories(self): return []
        def categoryById(self, cid): return None
        def categoryForTask(self, task): return None

    nas_task = NasTask.fromRemoteDict({{
        "id": "p3-1",
        "name": "demo.iso",
        "url": "https://example.com/demo.iso",
        "status": "running",
        "fileSize": 1000,
        "outputFolder": "/vol1/downloads",
    }}, nasHost="192.168.1.10", nasHostname="fnos-p3")
    card = NasTaskCard(nas_task, FakeTaskService(), FakeFeatureService(), FakeCategoryService())
    tooltip_calls = [0]
    orig_set_tooltip = card.nasBadge.setToolTip
    def counting_tooltip(text):
        tooltip_calls[0] += 1
        return orig_set_tooltip(text)
    card.nasBadge.setToolTip = counting_tooltip
    card._refreshNasBadge()
    card._refreshNasBadge()
    assert tooltip_calls[0] == 0, f"Expected 0 redundant setToolTip calls, got {{tooltip_calls[0]}}"
    nas_task.remotePath = "/vol2/movies/demo.iso"
    card._refreshNasBadge()
    assert tooltip_calls[0] == 1, f"Expected 1 setToolTip call after remotePath change, got {{tooltip_calls[0]}}"

    # P4. _safeInitialPull runs all 5 pulls concurrently and tolerates individual failures
    async def check_p4():
        active = [0]
        peak = [0]
        called = []
        async def fake_step(name, fail=False):
            called.append(name)
            active[0] += 1
            peak[0] = max(peak[0], active[0])
            await asyncio.sleep(0.05)
            active[0] -= 1
            if fail:
                raise RuntimeError(f"boom {{name}}")
            return {{}}
        client._isConnected = True
        orig_methods = (
            client._pullDiscoverMetadata,
            client.fetchRoots,
            client.fetchRemoteSettings,
            client.fetchPackSettings,
            client.fetchRuntimes,
        )
        client._pullDiscoverMetadata = lambda: fake_step("discover", fail=True)
        client.fetchRoots = lambda: fake_step("roots")
        client.fetchRemoteSettings = lambda: fake_step("settings")
        client.fetchPackSettings = lambda: fake_step("packSettings")
        client.fetchRuntimes = lambda: fake_step("runtimes")
        try:
            await client._safeInitialPull()
            assert len(called) == 5, called
            assert peak[0] >= 4, f"Expected concurrent execution (peak>=4), got peak={{peak[0]}}"
        finally:
            (
                client._pullDiscoverMetadata,
                client.fetchRoots,
                client.fetchRemoteSettings,
                client.fetchPackSettings,
                client.fetchRuntimes,
            ) = orig_methods
            client._isConnected = False
    asyncio.run(check_p4())

    # P5. discoverServers semaphore capped at 128
    disc_src = inspect.getsource(discoverServers)
    assert "Semaphore(128)" in disc_src and "Semaphore(1024)" not in disc_src

    # P6. Shared QFileIconProvider cache + in-place draft card reconciliation
    draft_mod._FILE_ICON_CACHE.clear()
    draft_mod._FILE_ICON_PROVIDER = None
    p_mp4_1 = draft_mod._fileIconPixmap("alpha.mp4")
    provider_ref = draft_mod._FILE_ICON_PROVIDER
    p_mp4_2 = draft_mod._fileIconPixmap("beta.MP4")
    assert provider_ref is not None and draft_mod._FILE_ICON_PROVIDER is provider_ref
    assert p_mp4_1.cacheKey() == p_mp4_2.cacheKey()

    class FakeDraft:
        parsingBusyChanged = GdSignal()
        parseSucceeded = GdSignal()
        parseFailed = GdSignal()
        itemsChanged = GdSignal()
        itemsCleared = GdSignal()
        def items(self): return []
        def urls(self): return []
        def taskByUrl(self, u): return None
        def errorByUrl(self, u): return None
        def failCount(self): return 0
        def canConfirm(self): return False
        def clear(self): pass
        def parse(self, urls): pass
        def refreshFailed(self): pass
        def setBaseOptions(self, opts): pass

    class FakeDraftFeatureService:
        def fileTypes(self): return []
        def draftCard(self, *a, **kw): return None

    parent = QWidget()
    dialog = TaskDraftDialog(FakeDraft(), FakeDraftFeatureService(), FakeCategoryService(), parent=parent)
    ctrl = NasDraftController(pack, dialog, lambda: None)
    pack.client._isConnected = True
    pack.client._roots = [{{"path": "/vol1/downloads", "isDefault": True}}]
    pack.client._defaultRoot = "/vol1/downloads"
    pack.client.runAsync = lambda coro, **kw: coro.close()
    ctrl._setMode("nas")

    url1 = "https://www.bilibili.com/video/BV1reconcile"
    state1 = {{
        "items": [{{
            "url": url1,
            "name": "video-a.mp4",
            "fileSize": 1048576,
            "isParsing": False,
            "packFields": {{
                "duration": 120,
                "startTime": 0,
                "endTime": 120,
                "controls": [
                    {{"id": "video", "title": "视频", "value": "80-7", "options": [{{"key": "80-7", "label": "1080P"}}, {{"key": "64-7", "label": "720P"}}], "isOptional": True}},
                    {{"id": "cover", "title": "封面", "value": "1", "isToggle": True, "isOptional": True}},
                ],
            }},
        }}],
    }}
    ctrl._renderNasDraft(state1)
    card1 = dialog.draftGroup._cardByUrl[url1]
    assert isinstance(card1, NasDraftCard)

    # Track spurious controlChanged emissions during in-place update
    spurious = []
    card1.controlChanged.connect(lambda *a: spurious.append(a))

    # Update name, fileSize, control values, trim range -> MUST keep same NasDraftCard instance
    state2 = {{
        "items": [{{
            "url": url1,
            "name": "video-renamed.mp4",
            "fileSize": 2097152,
            "isParsing": False,
            "packFields": {{
                "duration": 120,
                "startTime": 10,
                "endTime": 60,
                "controls": [
                    {{"id": "video", "title": "视频", "value": "64-7", "options": [{{"key": "80-7", "label": "1080P"}}, {{"key": "64-7", "label": "720P"}}], "isOptional": True}},
                    {{"id": "cover", "title": "封面", "value": "", "isToggle": True, "isOptional": True}},
                ],
            }},
        }}],
    }}
    ctrl._renderNasDraft(state2)
    assert dialog.draftGroup._cardByUrl[url1] is card1, "NasDraftCard should be updated in place!"
    assert card1.nameLabel.text() == "video-renamed.mp4"
    assert card1._controlButtons["video"].selectedValue() == "64-7"
    assert not card1._controlButtons["cover"].isChecked()
    assert card1._rangeSlider.startValue() == 10 and card1._rangeSlider.endValue() == 60
    assert not spurious, f"In-place update must not emit controlChanged: {{spurious}}"

    # Kind change (NasDraftCard -> FailedDraftCard) MUST fall back cleanly to rebuild
    ctrl._renderNasDraft({{"items": [{{"url": url1, "isParsing": False, "error": {{"message": "404"}}}}]}})
    assert isinstance(dialog.draftGroup._cardByUrl[url1], FailedDraftCard)
    assert dialog.draftGroup._cardByUrl[url1] is not card1

    print("PERF_BATCH1_AND_BATCH3_OK")
    """
    res = _run_gd3_subprocess(script)
    assert res.returncode == 0, f"STDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "PERF_BATCH1_AND_BATCH3_OK" in res.stdout
