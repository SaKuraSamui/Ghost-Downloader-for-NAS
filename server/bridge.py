"""fnOS thin Bridge subclass directly inheriting upstream Ghost-Downloader-3 android/bridge.py.

Overrides only the genuine fnOS seams:
1. Shared single asyncio event loop lifecycle (`__init__`, `start`, `astop`, `stop`)
2. Zero-SSRF same-origin media proxy (`./api/media/{token}` for covers & storyboard sprites)
3. Unified async `call(name, *args)` RPC entry + Web/PC Peer Link compatibility (`remote` draft + pairing)
4. No-op Android APK update hooks + NasFilesystem authorized-root enforcement
"""
from __future__ import annotations

import asyncio, inspect, json, secrets, socket, time, uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any

from loguru import logger

from server.bootstrap import setup_engine_paths
from server.flow_hub import FlowHub
from server.platform_env import DEFAULT_STREAM_TOKEN_TTL, detectPlatform, signStreamToken

setup_engine_paths()

from app.config.cfg import cfg  # noqa: E402
from app.config.constants import VERSION  # noqa: E402
from app.models.task import TaskError  # noqa: E402
from app.platform.file_watcher import createFileWatcher  # noqa: E402
from upstream_bridge import Bridge as UpstreamBridge, deletePermanently  # noqa: E402

_BLOCKED = frozenset({
    "start", "stop", "astop", "activate", "call", "request", "version", "isReady",
    "registerMedia", "resolveMedia", "registerPeer", "unregisterPeer", "requestPeerPair",
    "browserExtension", "regenerateBrowserToken", "setBrowserPairApproval", "installBrowserExtension",
})
_JSON_STR_METHODS = frozenset({
    "delete", "pauseTasks", "applyTaskFileEdits", "applyTaskEdit", "setTaskCategory",
    "moveToFront", "submitTasks", "addIncoming", "applyDraftEdit",
    "addCategory", "updateCategory", "reorderCategories",
    "addIdentityPreset", "updateIdentityPreset", "addHeadersPreset", "updateHeadersPreset",
})
_MAX_MEDIA_CACHE = 256
_DEFAULT_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
_LOG_SINK_INSTALLED = False
_ACTIVE_NAS_FS: Any = None
_PATCHED_SERVICES = False


class BridgeError(Exception):
    def __init__(self, code: str, message: str, params: dict[str, Any] | None = None, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.params, self.status = code, message, params or {}, status

    def toDict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "params": self.params}


def _decode(val: Any) -> Any:
    if isinstance(val, str):
        try: return json.loads(val)
        except json.JSONDecodeError: return val
    return val


def _installSecurityHooks(nasFs: Any) -> None:
    """Enforce NasFilesystem authorized-root whitelist & LAN Aria2 CORS without forking vendor_engine."""
    global _ACTIVE_NAS_FS, _PATCHED_SERVICES
    _ACTIVE_NAS_FS = nasFs
    if _PATCHED_SERVICES:
        return
    _PATCHED_SERVICES = True

    import app.services.aria2_rpc as aria2_mod
    import app.services.browser_service as browser_mod

    origParseTarget = aria2_mod.parseTarget
    origBuildHttpResponse = aria2_mod.buildHttpResponse
    origToTaskOptions = browser_mod.toTaskOptions

    def guardedParseTarget(options: dict, defaultFolder: Path) -> tuple[Path, str]:
        folder, name = origParseTarget(options, defaultFolder)
        if _ACTIVE_NAS_FS is not None and not _ACTIVE_NAS_FS.isPathAllowed(folder):
            raise aria2_mod.RpcError("Target directory is outside authorized NAS storage roots.")
        return folder, name

    def hardenedBuildHttpResponse(status: int, body: bytes = b"", headers: dict[str, str] | None = None) -> bytes:
        resp = origBuildHttpResponse(status, body, headers)
        if not cfg.isLoopbackOnly.value and not (cfg.aria2RpcToken.value or "").strip():
            resp = resp.replace(b"Access-Control-Allow-Origin: *\r\n", b"", 1)
        return resp

    def guardedToTaskOptions(source: str, payload: dict):
        opts = origToTaskOptions(source, payload)
        outFolder = getattr(opts, "outputFolder", None)
        if outFolder is not None and _ACTIVE_NAS_FS is not None and not _ACTIVE_NAS_FS.isPathAllowed(outFolder):
            raise ValueError("Target directory is outside authorized NAS storage roots.")
        return opts

    aria2_mod.parseTarget = guardedParseTarget
    aria2_mod.buildHttpResponse = hardenedBuildHttpResponse
    browser_mod.toTaskOptions = guardedToTaskOptions


class Bridge(UpstreamBridge):
    """Zero-fork fnOS Bridge inheriting all 60+ upstream projections and commands."""

    def __init__(
        self,
        flows: FlowHub,
        *,
        loop: asyncio.AbstractEventLoop,
        crxPath: Path | None = None,
        nasFs: Any | None = None,
    ) -> None:
        global _LOG_SINK_INSTALLED
        from app.config.paths import APP_DATA_DIR, APP_DIR
        from app.engine import Engine
        from app.models.pack import PackServices
        from app.services.coroutine_runner import CoroutineRunner
        from server.update_service import NAS_APP_VERSION, NasUpdateService

        self._flows, self._loop, self._nasFs = flows, loop, nasFs
        self._isReady = self._isTasksPending = False
        self._missingTaskIds: set[str] = set()
        self._checksumTickWorkId: str | None = None
        self._pendingTasks: set[asyncio.Task] = set()
        self._editTasks: dict[str, asyncio.Task] = {}
        self._confirmingDraftId: str | None = None
        self._lastUpdatePercent: int | None = None
        self._releaseNotes: dict[str, dict] = {}
        self._packAdapters: dict[str, Any] = {}
        self._packStates: dict[str, list[str]] = {}
        self._mediaCache: OrderedDict[str, tuple[str, dict[str, str]]] = OrderedDict()
        self._mediaReverse: dict[tuple[str, tuple[tuple[str, str], ...]], str] = {}
        self._connectedPeers: dict[str, dict[str, Any]] = {}
        self._peerSockets: dict[str, Any] = {}
        self._peerPairRequest: dict[str, Any] | None = None
        self._peerPairFuture: asyncio.Future[bool] | None = None

        APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
        if not _LOG_SINK_INSTALLED:
            logger.add(f"{APP_DATA_DIR}/GhostDownloader.log", rotation="512 KB", retention=3)
            _LOG_SINK_INSTALLED = True
        cfg.load(f"{APP_DATA_DIR}/UserConfig.json")
        if not (cfg.peerLinkToken.value or "").strip():
            cfg.set(cfg.peerLinkToken, secrets.token_urlsafe(24))
        if not (cfg.serverId.value or "").strip():
            cfg.set(cfg.serverId, uuid.uuid4().hex[:12])
        if self._nasFs is not None:
            _installSecurityHooks(self._nasFs)

        self._coroutineRunner = CoroutineRunner(dispatcher=loop.call_soon, isAlive=None, loop=loop)
        self._fileWatcher = createFileWatcher(loop, self._coroutineRunner.post)
        self._engine = Engine(
            self._coroutineRunner, self._fileWatcher,
            loadCrx=lambda: b"",
            deleteRecoverably=deletePermanently,
        )
        e = self._engine
        self._categoryService, self._speedMeter, self._taskService = e.categoryService, e.speedMeter, e.taskService
        self._nameConflictQueue, self._runtimeStatusService, self._featureService = e.nameConflictQueue, e.runtimeStatusService, e.featureService
        self._browserService, self._aria2RpcService = e.browserService, e.aria2RpcService
        self._updateService = NasUpdateService(
            self._coroutineRunner,
            platform=detectPlatform(),
            appDir=APP_DIR,
            dataDir=APP_DATA_DIR,
            currentVersion=NAS_APP_VERSION,
        )

        self._loadPacks(PackServices(coroutineRunner=self._coroutineRunner, speedMeter=self._speedMeter))
        cfg.load(f"{APP_DATA_DIR}/UserConfig.json")
        if not (cfg.peerLinkToken.value or "").strip():
            cfg.set(cfg.peerLinkToken, secrets.token_urlsafe(24))
        if not (cfg.serverId.value or "").strip():
            cfg.set(cfg.serverId, uuid.uuid4().hex[:12])

        self._drafts = {
            "main": self._buildDraftAdapter("main", "draftState"),
            "overlay": self._buildDraftAdapter("overlay", "draftOverlay"),
            "remote": self._buildDraftAdapter("remote", "draftRemote"),
        }

        self._aria2RpcService.taskDraftRequested.connect(self._onTaskDraftRequested)
        self._aria2RpcService.parseFailed.connect(self._onParseFailed)
        self._aria2RpcService.listenStateChanged.connect(self._emitAria2Rpc)
        self._aria2RpcService.listenStateChanged.connect(self._emitKeepAlive)
        cfg.isLoopbackOnly.valueChanged.connect(self._onLoopbackChanged)
        for item in (cfg.isPeerLinkEnabled, cfg.peerLinkPort, cfg.peerLinkToken):
            item.valueChanged.connect(self._emitPeerLink)

    @property
    def version(self) -> str: return VERSION
    @property
    def isReady(self) -> bool: return self._isReady

    def _onLoopbackChanged(self, *_args) -> None:
        if hasattr(self._aria2RpcService, "rebind"):
            self._aria2RpcService.rebind()

    def _assertAllowedFolder(self, folder: Path | str) -> None:
        if self._nasFs is not None and str(folder).strip() and not self._nasFs.isPathAllowed(folder):
            msg = (
                "目标目录不在允许访问的 Docker 挂载目录范围内（请检查卷挂载与 GD_DOWNLOAD_ROOTS 配置）"
                if getattr(self._nasFs, "isMountMode", False)
                else "目标目录不在允许访问的共享目录范围内"
            )
            raise ValueError(msg)

    # ---- Seam 1: Shared asyncio lifecycle (BrowserService intentionally disabled on NAS) ----

    def activate(self) -> None:
        from app.config.paths import APP_DATA_DIR

        self._taskService.resumeSaved()
        self._featureService.activate()
        self._aria2RpcService.start()
        self._setupFlows()
        self._emitAria2Rpc()
        logger.info("Engine started ({} headless, BrowserService disabled), dataDir={}", detectPlatform(), APP_DATA_DIR)

    def start(self) -> None:
        self.activate()
        self._emitRuntimes()
        self._emitPackSettings()
        self._emitUpdate()
        self._flows.setState("nameConflict", None)
        self._emitPeerLink()
        self._emitPeerPairRequest()
        self._loop.call_later(3.0, self._runStartupChecks)
        self._isReady = True

    async def astop(self) -> None:
        self._isReady = False
        if self._peerPairFuture is not None and not self._peerPairFuture.done():
            self._peerPairFuture.set_result(False)
        for t in list(self._editTasks.values()): t.cancel()
        self._editTasks.clear()
        for adapter in self._drafts.values(): self._clearProbes(adapter)
        if self._checksumTickWorkId:
            self._coroutineRunner.cancel(self._checksumTickWorkId); self._checksumTickWorkId = None
        try:
            self._taskService.stop(); self._taskService.flush(); self._speedMeter.stop()
            self._aria2RpcService.stop()
            for pack in list(self._featureService.packs):
                try: await pack.deactivate()
                except Exception as ex: logger.opt(exception=ex).warning("Pack {} deactivate error", pack.packId)
            self._taskService.flush()
        finally:
            cur = asyncio.current_task()
            for t in list(self._coroutineRunner._running.values()):
                if t is not cur: t.cancel()
            self._coroutineRunner._pending.clear(); self._coroutineRunner._running.clear()
            try: self._fileWatcher.close()
            except Exception: pass

    def stop(self) -> None:
        self._isReady = False
        try:
            self._taskService.stop(); self._taskService.flush(); self._speedMeter.stop()
            self._aria2RpcService.stop(); self._featureService.deactivate(); self._taskService.flush()
        finally:
            try: self._fileWatcher.close()
            except Exception: pass

    def keepAlive(self) -> dict:
        from app.models.task import TaskStatus
        from app.services.port_listener import ListenStatus

        running = [t for t in self._taskService.tasks if t.status in (TaskStatus.RUNNING, TaskStatus.WAITING)]
        if running:
            snapshots = [t.currentSnapshot() for t in running]
            return {
                "reason": "downloading",
                "count": len(running),
                "progress": sum(s[0] for s in snapshots) / len(running),
                "speed": sum(s[1] for s in snapshots),
            }
        if seeding := sum(t.isSeeding for t in self._taskService.tasks):
            return {"reason": "seeding", "count": seeding}
        if self._aria2RpcService.listenState.status == ListenStatus.LISTENING:
            return {"reason": "serving"}
        if self._pendingTasks or (cfg.isAria2RpcEnabled.value and self._aria2RpcService.listenState.status == ListenStatus.OFF):
            return {"reason": "starting"}
        return {"reason": ""}

    # ---- Seam 2: Peer Link status, pairing & connected PC peers ----

    def peerLinkStatus(self) -> dict[str, Any]:
        return {
            "enabled": bool(cfg.isPeerLinkEnabled.value),
            "port": int(cfg.peerLinkPort.value),
            "token": str(cfg.peerLinkToken.value or ""),
            "serverId": str(cfg.serverId.value or ""),
            "allowRemotePairing": bool(cfg.allowRemotePairing.value),
            "discoverEnabled": bool(cfg.isDiscoverEnabled.value),
            "connectedPeers": list(self._connectedPeers.values()),
        }

    def createStreamToken(self, taskId: str, ttl: int = DEFAULT_STREAM_TOKEN_TTL) -> str:
        tid = str(taskId or "").strip()
        if not tid:
            raise ValueError("taskId is required")
        secret = (cfg.peerLinkToken.value or "").strip()
        if not secret:
            raise ValueError("Peer Link token is not initialized")
        return signStreamToken(secret, tid, ttl=int(ttl))

    def _emitPeerLink(self, *_args) -> None:
        self._flows.setState("peerLink", self.peerLinkStatus())

    def _emitPeerPairRequest(self) -> None:
        self._flows.setState("peerPairRequest", self._peerPairRequest)

    def registerPeer(self, clientName: str, address: str, ws: Any = None) -> str:
        peerId = f"peer_{secrets.token_hex(6)}"
        self._connectedPeers[peerId] = {
            "id": peerId,
            "clientName": (clientName or "Ghost Downloader PC").strip()[:64],
            "address": address,
            "connectedAt": time.time(),
        }
        if ws is not None:
            self._peerSockets[peerId] = ws
        self._emitPeerLink()
        return peerId

    def unregisterPeer(self, peerId: str) -> None:
        removed = self._connectedPeers.pop(peerId, None)
        self._peerSockets.pop(peerId, None)
        if removed is not None:
            self._emitPeerLink()

    async def requestPeerPair(self, clientName: str, version: str, address: str, timeout: float = 60.0) -> dict[str, Any]:
        hostname = socket.gethostname()
        serverId = str(cfg.serverId.value or "")
        if self._peerPairFuture is not None and not self._peerPairFuture.done():
            return {"approved": False, "token": None, "hostname": hostname, "serverId": serverId, "reason": "已有待处理的配对请求"}
        reqId = f"pair_{secrets.token_hex(8)}"
        self._peerPairRequest = {
            "id": reqId,
            "clientName": (clientName or "Ghost Downloader PC").strip()[:64],
            "version": (version or "").strip()[:32],
            "address": address,
        }
        fut: asyncio.Future[bool] = self._loop.create_future()
        self._peerPairFuture = fut
        self._emitPeerPairRequest()
        try:
            approved = await asyncio.wait_for(fut, timeout=timeout)
            if approved:
                return {"approved": True, "token": cfg.peerLinkToken.value, "hostname": hostname, "serverId": serverId, "reason": None}
            return {"approved": False, "token": None, "hostname": hostname, "serverId": serverId, "reason": "已拒绝配对请求"}
        except asyncio.TimeoutError:
            return {"approved": False, "token": None, "hostname": hostname, "serverId": serverId, "reason": "配对请求超时"}
        finally:
            if self._peerPairFuture is fut:
                self._peerPairFuture = None
                self._peerPairRequest = None
                self._emitPeerPairRequest()

    def approvePeerPair(self, requestId: str, approved: bool) -> None:
        if self._peerPairRequest and self._peerPairRequest["id"] == requestId and self._peerPairFuture and not self._peerPairFuture.done():
            self._peerPairFuture.set_result(bool(approved))

    def regeneratePeerLinkToken(self) -> str:
        token = secrets.token_urlsafe(24)
        cfg.set(cfg.peerLinkToken, token)
        for ws in list(self._peerSockets.values()):
            if not getattr(ws, "closed", True):
                self._loop.create_task(ws.close())
        self._emitPeerLink()
        return token

    # ---- Seam 3: Zero-SSRF same-origin media proxy ----

    def registerMedia(self, rawUrl: str, headers: dict[str, str] | None = None) -> str:
        url = ("https:" + u) if (u := (rawUrl or "").strip()).startswith("//") else u
        if not url.startswith(("http://", "https://")): return ""
        clean = {str(k): str(v) for k, v in (headers or {}).items() if k and v is not None}
        revKey = (url, tuple(sorted(clean.items())))
        if (existing := self._mediaReverse.get(revKey)) and existing in self._mediaCache:
            self._mediaCache.move_to_end(existing); return f"./api/media/{existing}"
        token = secrets.token_urlsafe(16)
        self._mediaCache[token], self._mediaReverse[revKey] = (url, clean), token
        while len(self._mediaCache) > _MAX_MEDIA_CACHE:
            _, (oldUrl, oldHdr) = self._mediaCache.popitem(last=False)
            self._mediaReverse.pop((oldUrl, tuple(sorted(oldHdr.items()))), None)
        return f"./api/media/{token}"

    def resolveMedia(self, token: str) -> tuple[str, dict[str, str]] | None:
        if (entry := self._mediaCache.get(token)) is not None: self._mediaCache.move_to_end(token)
        return entry

    def _coverHeaders(self, task, coverUrl: str) -> dict[str, str]:
        if "bili" in (getattr(task, "packId", "") or "").lower() or any(h in coverUrl.lower() for h in ("hdslb.com", "bilibili.com")):
            return {"Referer": "https://www.bilibili.com/", "User-Agent": _DEFAULT_UA}
        info = getattr(task, "_mediaInfo", None)
        if isinstance(info, dict) and isinstance(hdrs := info.get("http_headers"), dict) and hdrs:
            return {str(k): str(v) for k, v in hdrs.items() if k and v is not None}
        return {"User-Agent": _DEFAULT_UA}

    def _taskFields(self, task) -> dict:
        fields = super()._taskFields(task)
        if (raw := getattr(task, "coverUrl", "") or "") and (p := self.registerMedia(raw, self._coverHeaders(task, raw))):
            fields["coverUrl"] = p
        return fields

    def draft(self, draftId: str = "main") -> dict:
        data = super().draft(draftId)
        target = self._draftById(draftId)
        for itemDict in data.get("items", ()):
            t = target.draft.taskByUrl(itemDict["url"])
            if t and (raw := getattr(t, "coverUrl", "") or "") and (p := self.registerMedia(raw, self._coverHeaders(t, raw))):
                itemDict.setdefault("packFields", {})["coverUrl"] = p
        return data

    getDraft = draft

    async def draftPreview(self, url: str, draftId: str = "main") -> dict:
        raw = await super().draftPreview(url, draftId)
        if not isinstance(raw, dict): return {"sheets": []}
        headers = dict(raw.get("headers") or {})
        return {
            "sheets": [{**s, "url": p} for s in (raw.get("sheets") or []) if isinstance(s, dict) and s.get("url") and (p := self.registerMedia(str(s["url"]), headers))],
            "headers": headers,
        }

    # ---- Seam 4: Async RPC entry, path whitelist & compatibility ----

    addIncoming = UpstreamBridge.submitTasks
    stopTask = UpstreamBridge.finishTask

    def setDraftOutputFolder(self, folder, draftId: str = "main"):
        self._assertAllowedFolder(folder)
        return super().setDraftOutputFolder(folder, draftId)

    def setDraftSubworkerCount(self, count, draftId: str = "main"):
        clamped = int(cfg.preBlockNum.validator.correct(int(count)))
        return super().setDraftSubworkerCount(clamped, draftId)

    def confirmDraft(self, autoStart=True, draftId: str = "main", shouldNotify: bool = False) -> list[str]:
        target = self._draftById(draftId)
        for item in target.draft.items():
            if item.task is not None:
                self._assertAllowedFolder(item.task.outputFolder)
        return super().confirmDraft(autoStart=autoStart, draftId=draftId, shouldNotify=shouldNotify)

    def applyDraftEdit(self, url: str, values: str, draftId: str = "main"):
        parsed = json.loads(values) if isinstance(values, str) else values
        if isinstance(parsed, dict) and parsed.get("outputFolder"):
            self._assertAllowedFolder(parsed["outputFolder"])
        return super().applyDraftEdit(url, values, draftId)

    async def applyTaskEdit(self, taskId: str, values: str) -> None:
        parsed = json.loads(values) if isinstance(values, str) else values
        if isinstance(parsed, dict) and parsed.get("outputFolder"):
            self._assertAllowedFolder(parsed["outputFolder"])
        return await super().applyTaskEdit(taskId, values)

    def setSetting(self, name: str, value):
        if name == "downloadFolder" and value:
            self._assertAllowedFolder(value)
        return super().setSetting(name, value)

    def setDraft(self, *args):
        draftId, rest = (args[0], args[1:]) if args and args[0] in self._drafts else ("main", args)
        url, action, *params = rest
        if action in {"setSelection", "setSubtitles"} and params and isinstance(params[0], list):
            params[0] = ",".join(map(str, params[0]))
        elif action == "applyFileEdits" and params and not isinstance(params[0], str):
            params[0] = json.dumps(params[0], ensure_ascii=False)
        return super().setDraft(draftId, url, action, *params)

    def taskDetail(self, taskId: str) -> dict:
        res = super().taskDetail(taskId)
        if "task" not in res: return res
        t = res["task"]
        return {**t, **res, "canRename": bool(t.get("canEdit")) and t.get("status") not in {"RUNNING", "COMPLETED"} and t.get("received", 0) == 0}

    def packInfos(self) -> list[dict]:
        return [{"packId": p.packId, "name": type(p).__name__, "version": p.manifest.version, "capturedLinks": p.capturedLinks or ""} for p in self._featureService.packs if p.manifest]

    def _emitSettings(self, *_args) -> None:
        super()._emitSettings(*_args)
        self._emitPackSettings()

    def _emitPackSettings(self) -> None:
        self._setState("packSettings", self.packSettings())

    def packSettings(self) -> dict[str, dict[str, Any]]:
        from app.config.cfg import ConfigItem

        result: dict[str, dict[str, Any]] = {}
        for pack in self._featureService.packs:
            packCfg = getattr(pack, "config", None)
            if packCfg is None:
                continue
            items: dict[str, Any] = {}
            for attrName, attrValue in packCfg.__class__.__dict__.items():
                if isinstance(attrValue, ConfigItem):
                    items[attrName] = attrValue.value
            if items:
                result[pack.packId] = items
        return result

    def setPackSetting(self, packId: str, key: str, value: Any) -> Any:
        pack = self._featureService.packById(packId)
        if pack is None or getattr(pack, "config", None) is None:
            raise ValueError(f"Unknown pack or pack config: {packId}")
        cfgKey = f"pack_{pack.config.__class__.__name__}_{key}"
        if cfgKey not in cfg.byName:
            raise ValueError(f"Unknown pack setting: {packId}.{key}")
        self.setSetting(cfgKey, value)
        return cfg.byName[cfgKey].value

    def packUis(self) -> dict[str, dict[str, Any]]:
        from app.config.cfg import BoolValidator, ConfigItem, FolderValidator, OptionsValidator, RangeValidator

        result: dict[str, dict[str, Any]] = {}
        for pack in self._featureService.packs:
            packId = pack.packId
            adapter = self._packAdapters.get(packId)
            packCfg = getattr(pack, "config", None)
            entry: dict[str, Any] = {
                "name": type(pack).__name__,
            }
            if adapter is not None and (uiClass := getattr(adapter, "UI_CLASS", None)):
                entry["uiClass"] = uiClass
            if adapter is not None and callable(optFn := getattr(adapter, "settingOptions", None)):
                try:
                    entry["settingOptions"] = optFn()
                except Exception:
                    pass
            if packCfg is not None:
                cls = packCfg.__class__
                entry["configClass"] = cls.__name__
                fields: list[dict[str, Any]] = []
                for attrName, attrValue in cls.__dict__.items():
                    if not isinstance(attrValue, ConfigItem):
                        continue
                    v = attrValue.validator
                    if isinstance(v, BoolValidator):
                        ftype = "bool"
                    elif isinstance(v, OptionsValidator):
                        ftype = "options"
                    elif isinstance(v, RangeValidator):
                        ftype = "range"
                    elif isinstance(v, FolderValidator):
                        ftype = "folder"
                    else:
                        ftype = "str"
                    fmeta: dict[str, Any] = {
                        "key": attrName,
                        "cfgKey": f"pack_{cls.__name__}_{attrName}",
                        "type": ftype,
                        "value": attrValue.value,
                        "default": attrValue.defaultValue,
                    }
                    if isinstance(v, OptionsValidator):
                        fmeta["options"] = list(v.options)
                    elif isinstance(v, RangeValidator):
                        fmeta["min"] = v.min
                        fmeta["max"] = v.max
                    fields.append(fmeta)
                entry["fields"] = fields
            if "uiClass" in entry or entry.get("fields"):
                result[packId] = entry
        return result

    def runtimes(self) -> list[dict]:
        rows = super().runtimes()
        byId = {r.runtimeId: r for r in self._featureService.runtimes()}
        for row in rows:
            rt = byId.get(row["id"])
            row["isAppManaged"] = bool(rt and rt.isAppManaged())
            row["icon"] = getattr(rt, "icon", "") if rt else ""
            row["isRecommended"] = bool(getattr(rt, "isRecommended", False)) if rt else False
            row["path"] = self._runtimeStatusService.status(rt).path if rt else ""
        return rows

    def uninstallRuntime(self, runtimeId: str) -> bool:
        runtime = self._runtimeById(runtimeId)
        if runtime is None or not runtime.isAppManaged():
            return False
        self._runtimeStatusService.cancelInstall(runtime)
        runtime.delete()
        self._runtimeStatusService.invalidate(runtime)
        return True

    async def call(self, name: str, *args: Any) -> Any:
        if not name or name.startswith("_") or name in _BLOCKED or not callable(fn := getattr(self, name, None)):
            raise BridgeError("METHOD_NOT_FOUND", f"Unknown bridge method: {name}", status=404)
        callArgs = [json.dumps(a, ensure_ascii=False) if isinstance(a, (dict, list)) else a for a in args] if name in _JSON_STR_METHODS else list(args)
        try:
            res = fn(*callArgs)
            return _decode(await res if inspect.isawaitable(res) else res)
        except BridgeError:
            raise
        except (TypeError, ValueError) as e:
            raise BridgeError("INVALID_ARGS" if isinstance(e, TypeError) else "INVALID_VALUE", str(e), status=400) from e
        except TaskError as e:
            d = e.toDict()
            raise BridgeError("TASK_ERROR", d.get("message", str(e)), d.get("params", {}), status=400) from e
        except Exception as e:
            logger.opt(exception=e).error("Bridge call {} failed", name)
            raise BridgeError("BRIDGE_ERROR", str(e), status=500) from e

    # ---- NAS Self-Update Engine & Disabled Browser Extension ----

    def _runStartupChecks(self) -> None:
        if self._isReady and cfg.shouldCheckUpdateAtStartup.value:
            self._updateService.check()

    def _onUpdateChanged(self, info) -> None:
        from server.update_service import UpdateState

        if getattr(info, "targetId", "app") != "app":
            return
        if info.state == UpdateState.DOWNLOADING:
            percent = int(info.progress)
            if percent == self._lastUpdatePercent:
                return
            self._lastUpdatePercent = percent
        else:
            self._lastUpdatePercent = None
        self._emitUpdate()

    def _emitUpdate(self) -> None:
        info = self._updateService.infoById("app")
        from server.update_service import NAS_APP_VERSION

        payload = info.toDict(ignoredVersion=cfg.ignoredUpdateVersion.value) if info else {
            "targetId": "app",
            "currentVersion": NAS_APP_VERSION,
            "latestVersion": "",
            "version": "",
            "state": "idle",
            "progress": 0,
            "error": None,
            "canSelfUpdate": self._updateService.canSelfUpdate(),
            "releaseUrl": "",
            "downloadUrl": "",
            "upgradeCommand": "",
            "ignoredVersion": cfg.ignoredUpdateVersion.value,
        }
        self._setState("update", payload)

    async def releaseNotes(self, version: str = "") -> dict:
        return await self._updateService.releaseNotes(version)

    def _emitBrowserExtension(self, *_args): pass
    def _emitPairRequest(self, request=None): pass
