"""FeaturePack entrypoint for Ghost Downloader 3 fnOS NAS Peer Link."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from loguru import logger
from PySide6.QtCore import QTimer

from app.config.cfg import ConfigItem, cfg
from app.models.pack import FeaturePack, PackServices

from .client import NasClient
from .config import FnosConfig
from .task import NasTask

if TYPE_CHECKING:
    from app.models.task import Task
    from app.view.cards.task_cards import TaskCard


class FnosPack(FeaturePack):
    """Connects desktop Ghost Downloader 3 to a fnOS NAS instance over LAN Peer Link."""

    packId = "fnos_pack"
    config = FnosConfig()

    def __init__(self, services: PackServices | None = None) -> None:
        super().__init__(services)
        runner = services.coroutineRunner if services is not None else None
        self.client: NasClient = NasClient(self.config, runner=runner)
        self._windowHook: Any = None
        self._syncTimer: QTimer | None = None
        self._watchedItems: list[ConfigItem] = []
        self._syncHooksInstalled = False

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
        self._syncTimer = QTimer(self.client)
        self._syncTimer.setSingleShot(True)
        self._syncTimer.setInterval(500)
        self._syncTimer.timeout.connect(self._triggerPcSync)

        self.client.connectionChanged.connect(self._onConnectionChangedForSync)
        self.config.syncPcSettings.valueChanged.connect(self._onSyncToggleChanged)

        # Watch safe general & non-fnos pack ConfigItems on global cfg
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
            (self.client.connectionChanged, self._onConnectionChangedForSync),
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

    def _onConnectionChangedForSync(self, connected: bool, _status: str) -> None:
        if connected and self.config.syncPcSettings.value:
            self._schedulePcSync(delayMs=200)

    def _onSyncToggleChanged(self, enabled: bool) -> None:
        if enabled and self.client.isConnected:
            self._schedulePcSync(delayMs=100)

    def _onLocalConfigChanged(self, *_args: Any) -> None:
        if self.config.syncPcSettings.value and self.client.isConnected:
            self._schedulePcSync(delayMs=500)

    def _schedulePcSync(self, delayMs: int = 500) -> None:
        if self._syncTimer is not None:
            self._syncTimer.start(delayMs)

    def _triggerPcSync(self) -> None:
        if not (self.config.syncPcSettings.value and self.client.isConnected):
            return
        self.client.runAsync(
            self.client.syncSettingsFromPc(cfg),
            failed=lambda exc: logger.warning("Auto-sync PC settings to NAS failed: {}", repr(exc)),
        )

    async def activate(self) -> None:
        runner = self._services.coroutineRunner if self._services is not None else None
        if runner is not None:
            runner.post(self._installWindowHook)
        else:
            self._installWindowHook()

        if (
            self.config.autoConnect.value
            and self.config.host.value.strip()
            and self.config.token.value.strip()
        ):
            await self.client.connect()

    async def deactivate(self) -> None:
        runner = self._services.coroutineRunner if self._services is not None else None
        if runner is not None:
            runner.post(self._uninstallWindowHook)
        else:
            self._uninstallWindowHook()

        await self.client.disconnect()

    def taskCardClass(self, task: Task) -> type[TaskCard] | None:
        if isinstance(task, NasTask):
            from .task_card import NasTaskCard
            return NasTaskCard
        return None
