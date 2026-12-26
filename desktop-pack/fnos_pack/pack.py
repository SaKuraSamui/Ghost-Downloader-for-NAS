"""FeaturePack entrypoint for Ghost Downloader 3 fnOS / Docker NAS Peer Link."""
from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from loguru import logger
from PySide6.QtCore import QTimer

from app.config.cfg import ConfigItem, cfg
from app.models.pack import FeaturePack, PackServices

from .client import NasClient, NasCluster
from .config import FnosConfig
from .task import NasTask
from .updater import PackUpdateService

if TYPE_CHECKING:
    from app.models.task import Task
    from app.view.cards.task_cards import TaskCard


class FnosPack(FeaturePack):
    """Connects desktop Ghost Downloader 3 to one or more fnOS / Docker NAS instances."""

    packId = "fnos_pack"
    config = FnosConfig()

    def __init__(self, services: PackServices | None = None) -> None:
        super().__init__(services)
        runner = services.coroutineRunner if services is not None else None
        self.cluster: NasCluster = NasCluster(self.config, runner=runner)
        self.updater: PackUpdateService = PackUpdateService(self)
        self._windowHook: Any = None
        self._syncTimer: QTimer | None = None
        self._watchedItems: list[ConfigItem] = []
        self._syncHooksInstalled = False

    @property
    def client(self) -> NasClient:
        """Backward-compatible alias for the currently active NasClient."""
        return self.cluster.activeClient

    @property
    def services(self) -> PackServices | None:
        return self._services

    def _installWindowHook(self) -> None:
        if self._windowHook is None:
            try:
                from .window_hook import WindowHook
                self._windowHook = WindowHook(self)
                self._windowHook.install()
            except Exception as exc:
                logger.opt(exception=exc).warning("FnosPack failed to install WindowHook")
        self._installSyncWatcher()

    def _uninstallWindowHook(self) -> None:
        self._uninstallSyncWatcher()
        hook = self._windowHook
        self._windowHook = None
        if hook is not None:
            try:
                hook.uninstall()
            except Exception as exc:
                logger.opt(exception=exc).warning("FnosPack failed to uninstall WindowHook")

    def _installSyncWatcher(self) -> None:
        if self._syncHooksInstalled:
            return
        self._syncHooksInstalled = True
        self._syncTimer = QTimer(self.cluster)
        self._syncTimer.setSingleShot(True)
        self._syncTimer.setInterval(500)
        self._syncTimer.timeout.connect(self._triggerPcSyncAll)

        self.cluster.connectionChanged.connect(self._onClusterConnectionChanged)
        self.config.syncPcSettings.valueChanged.connect(self._onSyncToggleChanged)

        for attrName in dir(cfg.__class__):
            if attrName.startswith("pack_FnosConfig_"):
                continue
            isGeneral = attrName in NasClient.SYNCABLE_GENERAL_KEYS
            isPackItem = attrName.startswith("pack_")
            if not (isGeneral or isPackItem):
                continue
            item = getattr(cfg, attrName, None)
            if not isinstance(item, ConfigItem):
                continue
            if not NasClient.isSyncableConfigItem(attrName, item):
                continue
            try:
                item.valueChanged.connect(self._onLocalConfigChanged)
                self._watchedItems.append(item)
            except Exception:
                continue

    def _uninstallSyncWatcher(self) -> None:
        if not self._syncHooksInstalled:
            return
        self._syncHooksInstalled = False
        if self._syncTimer is not None:
            self._syncTimer.stop()
            self._syncTimer.deleteLater()
            self._syncTimer = None
        for sig, slot in (
            (self.cluster.connectionChanged, self._onClusterConnectionChanged),
            (self.config.syncPcSettings.valueChanged, self._onSyncToggleChanged),
        ):
            try:
                sig.disconnect(slot)
            except Exception:
                pass
        for item in self._watchedItems:
            try:
                item.valueChanged.disconnect(self._onLocalConfigChanged)
            except Exception:
                pass
        self._watchedItems.clear()

    def _onClusterConnectionChanged(self, serverId: str, connected: bool, _status: str) -> None:
        if not connected:
            return
        client = self.cluster.clientById(serverId)
        if client is not None and client.profile is not None and client.profile.syncPcSettings:
            self._schedulePcSync(delayMs=200)

    def _onSyncToggleChanged(self, enabled: bool) -> None:
        if enabled and self.cluster.connectedClients:
            self._schedulePcSync(delayMs=100)

    def _onLocalConfigChanged(self, *_args: Any) -> None:
        if any(c.profile is not None and c.profile.syncPcSettings for c in self.cluster.connectedClients):
            self._schedulePcSync(delayMs=500)

    def _schedulePcSync(self, delayMs: int = 500) -> None:
        if self._syncTimer is not None:
            self._syncTimer.start(delayMs)

    def _triggerPcSyncAll(self) -> None:
        for client in self.cluster.connectedClients:
            profile = client.profile
            if profile is not None and not profile.syncPcSettings:
                continue
            client.runAsync(
                client.syncSettingsFromPc(cfg),
                failed=lambda exc, name=client.displayName: logger.warning(
                    "Auto-sync PC settings to {} failed: {}", name, repr(exc)
                ),
            )

    def _prepareMainThreadOnActivate(self) -> None:
        self.cluster.reloadFromConfig()
        self._installWindowHook()

    async def activate(self) -> None:
        runner = self._services.coroutineRunner if self._services is not None else None
        if runner is not None:
            loop = asyncio.get_running_loop()
            ready = asyncio.Event()

            def _onMainThread() -> None:
                try:
                    self._prepareMainThreadOnActivate()
                finally:
                    loop.call_soon_threadsafe(ready.set)

            runner.post(_onMainThread)
            await ready.wait()
        else:
            self._prepareMainThreadOnActivate()

        await self.cluster.connectAllAuto()

    async def deactivate(self) -> None:
        self.updater.cancel()
        runner = self._services.coroutineRunner if self._services is not None else None
        if runner is not None:
            runner.post(self._uninstallWindowHook)
        else:
            self._uninstallWindowHook()

        await self.cluster.disconnectAll()

    def taskCardClass(self, task: Task) -> type[TaskCard] | None:
        if isinstance(task, NasTask):
            from .task_card import NasTaskCard
            return NasTaskCard
        return None
