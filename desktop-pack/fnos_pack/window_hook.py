from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import FluentIcon, NavigationItemPosition

from .draft_panel import NasDraftController
from .setting_page import NasSettingPage
from .task import MergedTaskServiceProxy

if TYPE_CHECKING:
    pass


class WindowHook(QObject):
    """Zero-invasive QApplication event filter attaching fnOS UI to MainWindow & TaskDraftDialog."""

    ROUTE_KEY = "NasSettingPage"

    def __init__(self, pack: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._pack = pack
        self._installed = False
        self._attachedWindows: list[QWidget] = []

    def install(self) -> None:
        if self._installed:
            return
        app = QApplication.instance()
        if app is None:
            return
        app.installEventFilter(self)
        self._installed = True
        self._scanExistingWidgets()

    def uninstall(self) -> None:
        if not self._installed:
            return
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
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
