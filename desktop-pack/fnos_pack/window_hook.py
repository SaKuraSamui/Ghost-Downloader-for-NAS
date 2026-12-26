from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import (
    FluentIcon,
    FluentStyleSheet,
    InfoBar,
    InfoBarIcon,
    InfoBarPosition,
    NavigationItemPosition,
    PrimaryPushButton,
    PushButton,
)

from app.config.cfg import cfg
from app.models.task import TaskError

from .draft_panel import NasDraftController
from .setting_page import NasSettingPage
from .task import MergedTaskServiceProxy

if TYPE_CHECKING:
    pass


_IGNORED_STATUS_PREFIXES = (
    "未连接",
    "已断开",
    "未配置",
    "未填写",
    "正在连接",
    "已连接",
)
_RETRY_SUFFIX_RE = re.compile(r"[，,]\s*(?:将在\s*)?\d+\s*(?:s|秒)\s*后(?:自动)?(?:重试|重连).*$")
_BANNED_PUNCT_TRANS = str.maketrans({
    "\u300c": '"',
    "\u300d": '"',
    "\u300e": '"',
    "\u300f": '"',
    "\u00b7": " ",
    "\u2022": " ",
    "\u2027": " ",
    "\u30fb": " ",
    "\u2014": "-",
})


def _cleanFailureReason(statusText: str) -> str:
    text = str(statusText or "").strip()
    text = _RETRY_SUFFIX_RE.sub("", text).strip()
    text = text.translate(_BANNED_PUNCT_TRANS)
    text = re.sub(r"^无法连接到\s*", "", text)
    return re.sub(r"\s{2,}", " ", text).strip()


class WindowHook(QObject):
    """Zero-invasive QApplication event filter attaching fnOS UI to MainWindow & TaskDraftDialog."""

    ROUTE_KEY = "NasSettingPage"

    def __init__(self, pack: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pack = pack
        self._installed = False
        self._attachedWindows: list[QWidget] = []
        self._failedBars: dict[str, InfoBar] = {}
        self._notifiedFailures: set[str] = set()
        self._pendingFailures: dict[str, str] = {}
        self._clusterBound = False
        self._updaterBound = False
        self._didStartupUpdateCheck = False
        self._notifiedUpdateVersion = ""
        self._updateAvailableBar: InfoBar | None = None
        self._updateToast: Any = None

    def install(self) -> None:
        if self._installed:
            return
        app = QApplication.instance()
        if app is None:
            return
        app.installEventFilter(self)
        self._installed = True
        self._bindClusterSignals()
        self._bindUpdaterSignals()
        self._scanExistingWidgets()

    def uninstall(self) -> None:
        if not self._installed:
            return
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._unbindClusterSignals()
        self._unbindUpdaterSignals()
        self._closeAllFailureBars()
        self._closeUpdateWidgets()
        self._notifiedFailures.clear()
        self._pendingFailures.clear()
        self._installed = False
        self._attachedWindows.clear()

    def _scanExistingWidgets(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        for widget in app.topLevelWidgets():
            clsName = widget.__class__.__name__
            if clsName == "MainWindow":
                self._attachMainWindow(widget)
            elif clsName == "TaskDraftDialog":
                self._attachDraftDialog(widget)
            elif clsName == "StandaloneWrapper":
                inner = getattr(widget, "_dialog", None)
                if inner is not None and inner.__class__.__name__ == "TaskDraftDialog":
                    self._attachDraftDialog(inner)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(obj, QWidget):
            clsName = obj.__class__.__name__
            if clsName == "MainWindow":
                self._attachMainWindow(obj)
            elif clsName == "TaskDraftDialog":
                self._attachDraftDialog(obj)
            elif clsName == "StandaloneWrapper":
                inner = getattr(obj, "_dialog", None)
                if inner is not None and inner.__class__.__name__ == "TaskDraftDialog":
                    self._attachDraftDialog(inner)
        return super().eventFilter(obj, event)

    def _attachMainWindow(self, window: QWidget) -> None:
        if window.property("_fnosPackAttached"):
            return
        window.setProperty("_fnosPackAttached", True)
        self._attachedWindows.append(window)
        window.destroyed.connect(lambda *_, w=window: self._onWindowDestroyed(w))

        # 1. Insert "NAS 设置" right above SettingPage at NavigationItemPosition.BOTTOM index 0
        nav = getattr(window, "navigationInterface", None)
        if nav is not None and not self._hasNavItem(nav, self.ROUTE_KEY):
            nav.insertItem(
                0,
                routeKey=self.ROUTE_KEY,
                icon=FluentIcon.CLOUD,
                text="NAS 设置",
                onClick=lambda _checked=False, w=window: self.openNasSettings(w),
                position=NavigationItemPosition.BOTTOM,
            )

        # 2. Wrap TaskPage._taskService with MergedTaskServiceProxy (without touching engine.taskService)
        self._attachTaskPage(window)
        QTimer.singleShot(0, lambda w=window: self._attachTaskPage(w))

        # 3. Flush any startup auto-connect failure alerts queued before MainWindow appeared
        self._bindClusterSignals()
        self._bindUpdaterSignals()
        if self._pendingFailures:
            QTimer.singleShot(250, lambda w=window: self._flushPendingFailures(w))

        # 4. Schedule silent pack update check 3s after MainWindow appears (respecting GD3 setting)
        if not self._didStartupUpdateCheck:
            self._didStartupUpdateCheck = True
            QTimer.singleShot(3000, self._maybeCheckPackUpdate)

    @staticmethod
    def _hasNavItem(nav: Any, routeKey: str) -> bool:
        items = getattr(nav, "items", None)
        if isinstance(items, dict) and routeKey in items:
            return True
        panel = getattr(nav, "panel", None)
        panelItems = getattr(panel, "items", None)
        if isinstance(panelItems, dict) and routeKey in panelItems:
            return True
        try:
            return nav.widget(routeKey) is not None
        except Exception:
            return False

    def _onWindowDestroyed(self, window: QWidget) -> None:
        if window in self._attachedWindows:
            self._attachedWindows.remove(window)
        for sid, bar in list(self._failedBars.items()):
            try:
                if bar is None or bar.parentWidget() is window:
                    self._failedBars.pop(sid, None)
            except RuntimeError:
                self._failedBars.pop(sid, None)

    # ── Multi-server connection failure alerts (GD3-native bottom-right InfoBar) ──

    def _bindClusterSignals(self) -> None:
        if self._clusterBound:
            return
        cluster = getattr(self._pack, "cluster", None)
        if cluster is not None:
            cluster.connectionChanged.connect(self._onClusterConnectionChanged)
            cluster.serversChanged.connect(self._onClusterServersChanged)
            self._clusterBound = True
            return
        client = getattr(self._pack, "client", None)
        if client is not None and hasattr(client, "connectionChanged"):
            client.connectionChanged.connect(self._onSingleClientConnectionChanged)
            self._clusterBound = True

    def _unbindClusterSignals(self) -> None:
        if not self._clusterBound:
            return
        cluster = getattr(self._pack, "cluster", None)
        if cluster is not None:
            try:
                cluster.connectionChanged.disconnect(self._onClusterConnectionChanged)
            except (RuntimeError, TypeError):
                pass
            try:
                cluster.serversChanged.disconnect(self._onClusterServersChanged)
            except (RuntimeError, TypeError):
                pass
        else:
            client = getattr(self._pack, "client", None)
            if client is not None and hasattr(client, "connectionChanged"):
                try:
                    client.connectionChanged.disconnect(self._onSingleClientConnectionChanged)
                except (RuntimeError, TypeError):
                    pass
        self._clusterBound = False

    def _onSingleClientConnectionChanged(self, connected: bool, statusText: str) -> None:
        client = getattr(self._pack, "client", None)
        sid = str(getattr(client, "profileId", "") or "default")
        self._onClusterConnectionChanged(sid, connected, statusText)

    def _onClusterServersChanged(self) -> None:
        cluster = getattr(self._pack, "cluster", None)
        if cluster is None:
            return
        validIds = {p.id for p in cluster.profiles}
        for sid in list(self._failedBars):
            if sid not in validIds:
                self._closeFailureBar(sid)
        for sid in list(self._notifiedFailures):
            if sid not in validIds:
                self._notifiedFailures.discard(sid)
        for sid in list(self._pendingFailures):
            if sid not in validIds:
                self._pendingFailures.pop(sid, None)

    def _onClusterConnectionChanged(self, serverId: str, connected: bool, statusText: str) -> None:
        sid = str(serverId or "").strip()
        if not sid:
            return
        if connected:
            self._notifiedFailures.discard(sid)
            self._pendingFailures.pop(sid, None)
            self._closeFailureBar(sid)
            return

        cluster = getattr(self._pack, "cluster", None)
        client = cluster.clientById(sid) if cluster is not None else getattr(self._pack, "client", None)
        if client is None:
            return
        if bool(getattr(client, "isConnecting", False)):
            return
        if not bool(getattr(client, "hasCredentials", False)):
            return

        raw = str(statusText or "").strip()
        if not raw or any(raw.startswith(prefix) for prefix in _IGNORED_STATUS_PREFIXES):
            return
        if sid in self._notifiedFailures:
            return

        reason = _cleanFailureReason(raw) or "请检查网络或服务器状态"
        self._notifiedFailures.add(sid)

        window = self._findMainWindow()
        if window is not None:
            self._showFailureInfoBar(window, sid, reason)
        else:
            self._pendingFailures[sid] = reason

    def _flushPendingFailures(self, window: QWidget | None = None) -> None:
        target = window if isinstance(window, QWidget) else self._findMainWindow()
        if target is None or not self._pendingFailures:
            return
        try:
            if target.isHidden():
                return
        except RuntimeError:
            return
        pending = list(self._pendingFailures.items())
        self._pendingFailures.clear()
        for sid, reason in pending:
            cluster = getattr(self._pack, "cluster", None)
            client = cluster.clientById(sid) if cluster is not None else getattr(self._pack, "client", None)
            if client is None or bool(getattr(client, "isConnected", False)):
                continue
            self._showFailureInfoBar(target, sid, reason)

    def _showFailureInfoBar(self, window: QWidget, serverId: str, reason: str) -> None:
        self._closeFailureBar(serverId)
        cluster = getattr(self._pack, "cluster", None)
        profile = cluster.profileById(serverId) if cluster is not None else None
        client = cluster.clientById(serverId) if cluster is not None else getattr(self._pack, "client", None)
        if client is None:
            return

        serverName = (
            (profile.displayName if profile is not None else "")
            or str(getattr(client, "displayName", "") or "").strip()
            or "NAS"
        )
        isAuto = bool(getattr(profile, "autoConnect", True))
        title = f"{serverName} 自动连接失败" if isAuto else f"{serverName} 连接失败"

        infoBar = InfoBar(
            icon=InfoBarIcon.WARNING,
            title=title,
            content=reason,
            orient=Qt.Orientation.Horizontal,
            isClosable=True,
            duration=-1,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=window,
        )
        # Match GD3 native ProgressToast / onUpdateAvailable neutral Fluent surface
        infoBar.setProperty("type", "")
        FluentStyleSheet.INFO_BAR.apply(infoBar)

        retryButton = PrimaryPushButton(FluentIcon.SYNC, "立即重试")
        retryButton.clicked.connect(
            lambda _=False, sid=serverId, bar=infoBar: self._onRetryFailureClicked(sid, bar)
        )
        infoBar.addWidget(retryButton)

        settingsButton = PushButton(FluentIcon.SETTING, "前往设置")
        settingsButton.clicked.connect(
            lambda _=False, sid=serverId, w=window, bar=infoBar: self._onSettingsFailureClicked(sid, w, bar)
        )
        infoBar.addWidget(settingsButton)

        self._failedBars[serverId] = infoBar
        infoBar.destroyed.connect(
            lambda *_, sid=serverId, bar=infoBar: self._onFailureBarDestroyed(sid, bar)
        )
        infoBar.show()
        self._stackBelowModals(window, infoBar)

    @staticmethod
    def _activeModalOverlay(window: QWidget) -> QWidget | None:
        for child in window.children():
            if not isinstance(child, QWidget):
                continue
            try:
                if hasattr(child, "windowMask") and child.isVisible() and not getattr(child, "_isStandalone", False):
                    return child
            except RuntimeError:
                continue
        return None

    def _stackBelowModals(self, window: QWidget, bar: QWidget) -> None:
        def _apply() -> None:
            try:
                overlay = self._activeModalOverlay(window)
                if overlay is not None and bar.parentWidget() is window:
                    bar.stackUnder(overlay)
            except RuntimeError:
                pass

        _apply()
        QTimer.singleShot(0, _apply)

    def _onRetryFailureClicked(self, serverId: str, bar: InfoBar) -> None:
        self._closeFailureBar(serverId, bar)
        self._notifiedFailures.discard(serverId)
        self._pendingFailures.pop(serverId, None)
        cluster = getattr(self._pack, "cluster", None)
        client = cluster.clientById(serverId) if cluster is not None else getattr(self._pack, "client", None)
        if client is not None and hasattr(client, "runAsync"):
            client.runAsync(client.connect(), owner=self)

    def _onSettingsFailureClicked(self, serverId: str, window: QWidget, bar: InfoBar) -> None:
        self._closeFailureBar(serverId, bar)
        cluster = getattr(self._pack, "cluster", None)
        if cluster is not None:
            cluster.setActiveServer(serverId)
        self.openNasSettings(window)

    def _onFailureBarDestroyed(self, serverId: str, bar: InfoBar) -> None:
        if self._failedBars.get(serverId) is bar:
            self._failedBars.pop(serverId, None)

    def _closeFailureBar(self, serverId: str, expected: InfoBar | None = None) -> None:
        bar = self._failedBars.get(serverId)
        if bar is None:
            return
        if expected is not None and bar is not expected:
            return
        self._failedBars.pop(serverId, None)
        try:
            bar.close()
        except RuntimeError:
            pass

    def _closeAllFailureBars(self) -> None:
        for sid in list(self._failedBars):
            self._closeFailureBar(sid)

    # ── Pack self-update notifications (GD3-native InfoBar + ProgressToast) ──

    def _bindUpdaterSignals(self) -> None:
        if self._updaterBound:
            return
        updater = getattr(self._pack, "updater", None)
        if updater is not None and hasattr(updater, "changed"):
            updater.changed.connect(self._onPackUpdateChanged)
            self._updaterBound = True

    def _unbindUpdaterSignals(self) -> None:
        if not self._updaterBound:
            return
        updater = getattr(self._pack, "updater", None)
        if updater is not None and hasattr(updater, "changed"):
            try:
                updater.changed.disconnect(self._onPackUpdateChanged)
            except (RuntimeError, TypeError):
                pass
        self._updaterBound = False

    def _maybeCheckPackUpdate(self) -> None:
        updater = getattr(self._pack, "updater", None)
        if updater is None:
            return
        shouldCheck = getattr(cfg, "shouldCheckUpdateAtStartup", None)
        if shouldCheck is not None and not bool(shouldCheck.value):
            return
        updater.check()

    def _closeUpdateWidgets(self) -> None:
        if self._updateAvailableBar is not None:
            try:
                self._updateAvailableBar.close()
            except RuntimeError:
                pass
            self._updateAvailableBar = None
        if self._updateToast is not None:
            try:
                self._updateToast.close()
            except RuntimeError:
                pass
            self._updateToast = None

    def _onPackUpdateChanged(self, info: Any) -> None:
        window = self._findMainWindow()
        if window is None:
            return
        stateName = getattr(getattr(info, "state", None), "name", "")
        if stateName == "AVAILABLE":
            latest = str(getattr(info, "latestVersion", "") or "").strip()
            if not latest or latest == self._notifiedUpdateVersion:
                return
            self._notifiedUpdateVersion = latest
            self._showUpdateAvailableBar(window, info)
        elif stateName in ("DOWNLOADING", "READY", "FAILED"):
            if stateName != "DOWNLOADING" and self._updateAvailableBar is not None:
                try:
                    self._updateAvailableBar.close()
                except RuntimeError:
                    pass
                self._updateAvailableBar = None
            self._showUpdateProgressToast(window, info, stateName)

    def _showUpdateAvailableBar(self, window: QWidget, info: Any) -> None:
        if self._updateAvailableBar is not None:
            try:
                self._updateAvailableBar.close()
            except RuntimeError:
                pass
            self._updateAvailableBar = None

        updater = getattr(self._pack, "updater", None)
        latest = str(getattr(info, "latestVersion", "") or "").strip()
        releaseUrl = str(getattr(info, "releaseUrl", "") or "").strip()

        bar = InfoBar(
            icon=FluentIcon.CLOUD,
            title="检测到 NAS 功能包更新",
            content=f"最新版本: v{latest}" if latest else "检测到新版本",
            orient=Qt.Orientation.Horizontal,
            isClosable=True,
            duration=-1,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=window,
        )

        updateBtn = PrimaryPushButton(FluentIcon.DOWNLOAD, "立即更新")
        updateBtn.clicked.connect(
            lambda _=False, b=bar, u=updater: (b.close(), u.download() if u is not None else None)
        )
        bar.addWidget(updateBtn)

        if releaseUrl:
            detailBtn = PushButton(FluentIcon.CHAT, "查看详情")
            detailBtn.clicked.connect(
                lambda _=False, url=releaseUrl: QDesktopServices.openUrl(QUrl(url))
            )
            bar.addWidget(detailBtn)

        self._updateAvailableBar = bar
        bar.destroyed.connect(
            lambda *_, b=bar: setattr(self, "_updateAvailableBar", None) if self._updateAvailableBar is b else None
        )
        bar.show()
        self._stackBelowModals(window, bar)

    def _showUpdateProgressToast(self, window: QWidget, info: Any, stateName: str) -> None:
        updater = getattr(self._pack, "updater", None)
        onRetry = (lambda: updater.download()) if updater is not None else (lambda: None)

        try:
            from types import SimpleNamespace
            from app.services.update_service import UpdateState
            from app.view.components.progress_toast import ProgressToast

            mappedState = getattr(UpdateState, stateName, None)
            if mappedState is not None:
                if self._updateToast is None or self._updateToast.parentWidget() is not window:
                    self._updateToast = ProgressToast(onRetry=onRetry, parent=window)
                    self._updateToast.destroyed.connect(
                        lambda *_: setattr(self, "_updateToast", None)
                    )
                errText = _cleanFailureReason(str(getattr(info, "error", "") or ""))
                adapted = SimpleNamespace(
                    state=mappedState,
                    latestVersion=str(getattr(info, "latestVersion", "") or ""),
                    progress=float(getattr(info, "progress", 0.0) or 0.0),
                    error=TaskError(errText) if errText else None,
                )
                self._updateToast.setInfo(adapted)
                self._stackBelowModals(window, self._updateToast)
                return
        except Exception:
            pass

        # Fallback InfoBar when host ProgressToast is unavailable
        if self._updateToast is not None:
            try:
                self._updateToast.close()
            except RuntimeError:
                pass
            self._updateToast = None

        if stateName == "READY":
            bar = InfoBar(
                icon=InfoBarIcon.SUCCESS,
                title="NAS 功能包更新已就绪",
                content="重启软件后生效",
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                duration=-1,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=window,
            )
            restartBtn = PrimaryPushButton(FluentIcon.POWER_BUTTON, "重启生效")
            restartBtn.clicked.connect(QCoreApplication.quit)
            bar.addWidget(restartBtn)
        elif stateName == "FAILED":
            errText = _cleanFailureReason(str(getattr(info, "error", "") or "")) or "下载更新失败"
            bar = InfoBar(
                icon=InfoBarIcon.ERROR,
                title="NAS 功能包更新失败",
                content=errText,
                orient=Qt.Orientation.Horizontal,
                isClosable=True,
                duration=-1,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=window,
            )
            retryBtn = PrimaryPushButton(FluentIcon.SYNC, "立即重试")
            retryBtn.clicked.connect(lambda _=False, b=bar: (b.close(), onRetry()))
            bar.addWidget(retryBtn)
        else:
            return

        self._updateToast = bar
        bar.destroyed.connect(
            lambda *_, b=bar: setattr(self, "_updateToast", None) if self._updateToast is b else None
        )
        bar.show()
        self._stackBelowModals(window, bar)

    def openNasSettings(self, window: QWidget | None = None) -> None:
        target = window if isinstance(window, QWidget) else self._findMainWindow()
        if target is None:
            return
        showPage = getattr(target, "_showPage", None)
        if callable(showPage):
            showPage(self.ROUTE_KEY, lambda w=target: NasSettingPage(self._pack, parent=w))

    def _findMainWindow(self) -> QWidget | None:
        for w in list(self._attachedWindows):
            try:
                if w is not None and not w.isHidden():
                    return w
            except RuntimeError:
                self._attachedWindows.remove(w)
        app = QApplication.instance()
        if app is not None:
            for widget in app.topLevelWidgets():
                if widget.__class__.__name__ == "MainWindow":
                    return widget
        return self._attachedWindows[0] if self._attachedWindows else None

    def _attachTaskPage(self, window: QWidget) -> None:
        try:
            pages = getattr(window, "_pages", None)
        except RuntimeError:
            return
        taskPage = pages.get("TaskPage") if isinstance(pages, dict) else None
        if taskPage is None or taskPage.property("_fnosTaskProxyAttached"):
            return
        taskPage.setProperty("_fnosTaskProxyAttached", True)

        localService = getattr(taskPage, "_taskService", None)
        if localService is None:
            return
        source = getattr(self._pack, "cluster", None) or self._pack.client
        if not isinstance(localService, MergedTaskServiceProxy):
            taskPage._taskService = MergedTaskServiceProxy(localService, source)

        def onTasksChanged() -> None:
            try:
                refreshTimer = getattr(taskPage, "_refreshListTimer", None)
                if refreshTimer is not None:
                    refreshTimer.start()
                liveCards = getattr(taskPage, "_liveCards", None) or {}
                for tid, card in list(liveCards.items()):
                    if str(tid).startswith("nas:"):
                        card.refresh(force=True)
            except RuntimeError:
                pass

        def onProgressChanged(updates: list[Any]) -> None:
            try:
                liveCards = getattr(taskPage, "_liveCards", None) or {}
                if not liveCards:
                    return
                updatedIds: set[str] = set()
                for u in (updates or []):
                    tid = getattr(u, "taskId", None)
                    if isinstance(tid, str) and tid:
                        updatedIds.add(tid)
                    elif isinstance(u, dict) and u.get("id"):
                        updatedIds.add(f"nas:{u['id']}")
                for tid, card in list(liveCards.items()):
                    if str(tid).startswith("nas:") and (not updatedIds or tid in updatedIds):
                        card.refresh(force=True)
            except RuntimeError:
                pass

        source.tasksChanged.connect(onTasksChanged)
        source.taskProgressChanged.connect(onProgressChanged)
        taskPage.destroyed.connect(
            lambda *_: self._disconnectTaskPageSignals(source, onTasksChanged, onProgressChanged)
        )
        onTasksChanged()

    @staticmethod
    def _disconnectTaskPageSignals(client: Any, onTasksChanged, onProgressChanged) -> None:
        try:
            client.tasksChanged.disconnect(onTasksChanged)
        except (RuntimeError, TypeError):
            pass
        try:
            client.taskProgressChanged.disconnect(onProgressChanged)
        except (RuntimeError, TypeError):
            pass

    def _attachDraftDialog(self, dialog: QWidget) -> None:
        controller = getattr(dialog, "_fnosDraftController", None)
        if controller is not None:
            controller.onDialogShown()
            return
        parentWin = dialog.parentWidget()
        mainWin = parentWin if parentWin is not None and parentWin.__class__.__name__ == "MainWindow" else None
        controller = NasDraftController(
            self._pack,
            dialog,
            openNasSettings=lambda w=mainWin: self.openNasSettings(w),
        )
        dialog._fnosDraftController = controller
        controller.onDialogShown()
