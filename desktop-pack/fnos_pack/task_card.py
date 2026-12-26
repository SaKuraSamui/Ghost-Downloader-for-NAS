from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget
from qfluentwidgets import (
    Action,
    CheckBox,
    FluentIcon,
    IndeterminateProgressBar,
    InfoBar,
    InfoBarPosition,
    MessageBox,
    PrimaryToolButton,
    ProgressBar,
    RoundMenu,
    ToolButton,
    ToolTipFilter,
    isDarkTheme,
    themeColor,
)

from app.config.cfg import cfg
from app.models.task import SpecialFileSize, TaskStatus
from app.view.cards.task_cards import TaskCard

if TYPE_CHECKING:
    from app.models.task import Task
    from app.services.category_service import CategoryService
    from app.services.feature_service import FeatureService
    from app.services.task_service import TaskService


_VIDEO_EXTS = frozenset({".mp4", ".mkv", ".webm", ".avi", ".mov", ".flv", ".ts", ".m4v", ".wmv"})
_AUDIO_EXTS = frozenset({".mp3", ".flac", ".aac", ".m4a", ".ogg", ".opus", ".wav", ".wma"})
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".avif"})
_ARCHIVE_EXTS = frozenset({".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"})
_APP_EXTS = frozenset({".exe", ".msi", ".dmg", ".pkg", ".apk", ".deb", ".rpm", ".appimage"})


def _iconForFileName(name: str) -> FluentIcon:
    suffix = Path(name).suffix.lower()
    if suffix in _VIDEO_EXTS:
        return FluentIcon.VIDEO
    if suffix in _AUDIO_EXTS:
        return FluentIcon.MUSIC
    if suffix in _IMAGE_EXTS:
        return FluentIcon.PHOTO
    if suffix in _ARCHIVE_EXTS:
        return getattr(FluentIcon, "ZIP_FOLDER", FluentIcon.FOLDER)
    if suffix in _APP_EXTS:
        return FluentIcon.APPLICATION
    return FluentIcon.DOCUMENT


class NasBadgeWidget(QWidget):
    """Compact 18x18 NAS icon badge placed immediately after the filename."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(18, 18)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.installEventFilter(ToolTipFilter(self))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        accent = themeColor()
        bg = QColor(accent.red(), accent.green(), accent.blue(), 42 if isDarkTheme() else 28)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 4.0, 4.0)

        iconRect = QRectF(3.0, 3.0, 12.0, 12.0)
        FluentIcon.CLOUD.render(painter, iconRect.toRect(), fill=accent.name())


class NasTaskCard(TaskCard):
    """TaskCard subclass for remote fnOS NAS tasks."""

    def __init__(
        self,
        task: Task,
        taskService: TaskService,
        featureService: FeatureService,
        categoryService: CategoryService,
        parent: QWidget | None = None,
    ) -> None:
        self.nasBadge = NasBadgeWidget(parent)
        self.playButton = PrimaryToolButton(FluentIcon.PLAY, parent)
        self.openWithButton = ToolButton(FluentIcon.APPLICATION, parent)
        self._lastIconExt: str | None = None
        super().__init__(task, taskService, featureService, categoryService, parent)
        self.nasBadge.setParent(self)
        self.playButton.setParent(self)
        self.openWithButton.setParent(self)
        self._refreshNasBadge()

    def _initWidget(self) -> None:
        super()._initWidget()
        # Allow nameLabel to hug short names and elide long names without clipping nasBadge
        self.nameLabel.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self.nameLabel.setMinimumWidth(40)
        self.playButton.setToolTip(self.tr("在浏览器在线播放 NAS 视频"))
        self.playButton.installEventFilter(ToolTipFilter(self.playButton))
        self.playButton.hide()
        self.openWithButton.setToolTip(self.tr("选择打开方式（PotPlayer / VLC / 浏览器等）"))
        self.openWithButton.installEventFilter(ToolTipFilter(self.openWithButton))
        self.openWithButton.hide()
        self._hideLocalOnlyButtons()

    def _initLayout(self) -> None:
        nameRow = QHBoxLayout()
        nameRow.setContentsMargins(0, 0, 0, 0)
        nameRow.setSpacing(6)
        nameRow.addWidget(self.nameLabel)
        nameRow.addWidget(self.nasBadge, 0, Qt.AlignmentFlag.AlignVCenter)
        nameRow.addStretch(1)

        infoLayout = QHBoxLayout()
        for f in self.infoFields:
            infoLayout.addWidget(getattr(self, f"{f.name}Label"))
        infoLayout.addWidget(self.statusLabel)
        infoLayout.addStretch()

        contentLayout = QVBoxLayout()
        contentLayout.setContentsMargins(2, 8, 2, 8)
        contentLayout.addLayout(nameRow)
        contentLayout.addLayout(infoLayout)

        self.hBoxLayout = QHBoxLayout(self)
        self.hBoxLayout.setContentsMargins(12, 0, 12, 0)
        self.hBoxLayout.addWidget(self.checkBox)
        self.hBoxLayout.addWidget(self.iconLabel)
        self.hBoxLayout.addLayout(contentLayout, 1)
        for spec in self.buttons:
            if spec.name == "delete":
                self.hBoxLayout.addWidget(self.playButton)
                self.hBoxLayout.addWidget(self.openWithButton)
            self.hBoxLayout.addWidget(getattr(self, f"{spec.name}Button"))

    def _bind(self) -> None:
        super()._bind()
        self.playButton.clicked.connect(self._onPlayClicked)
        self.openWithButton.clicked.connect(self._showOpenWithMenu)

    def _hideLocalOnlyButtons(self) -> None:
        for attr in ("selectFilesButton", "checksumButton", "openFileButton", "openFolderButton"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.hide()
                btn.setEnabled(False)

    def _refreshNasBadge(self) -> None:
        hostLabel = getattr(self._task, "nasHostname", "") or getattr(self._task, "nasHost", "") or "飞牛 NAS"
        remotePath = getattr(self._task, "remotePath", "") or str(getattr(self._task, "outputFolder", "") or "")
        if remotePath:
            tip = self.tr("飞牛 NAS · {0}\n保存路径: {1}").format(hostLabel, remotePath)
        else:
            tip = self.tr("飞牛 NAS · {0}").format(hostLabel)
        self.nasBadge.setToolTip(tip)

    def _ensureProgressBarKind(self) -> None:
        wantsIndeterminate = self._task.fileSize in {SpecialFileSize.UNKNOWN, SpecialFileSize.NOT_SUPPORTED} or self._task.fileSize <= 0
        isIndeterminate = isinstance(self.progressBar, IndeterminateProgressBar)
        if wantsIndeterminate == isIndeterminate:
            return
        oldBar = self.progressBar
        wasVisible = oldBar.isVisible()
        self.progressBar = self._createProgressBar()
        self.progressBar.setGeometry(4, self.height() - 4, self.width() - 8, 4)
        self.progressBar.setVisible(wasVisible)
        oldBar.hide()
        oldBar.deleteLater()

    def refresh(self, force: bool = False) -> None:
        self._ensureProgressBarKind()
        self._refreshNasBadge()
        if self.nameLabel.text() != self._task.name:
            self.nameLabel.setText(self._task.name)
            self._refreshIcon()
        super().refresh(force=force)
        self._hideLocalOnlyButtons()

    def _isPlayableVideo(self) -> bool:
        isCompleted = getattr(self._task, "isCompleted", self._task.status == TaskStatus.COMPLETED)
        if not isCompleted:
            return False
        if hasattr(self._task, "isVideo"):
            return bool(self._task.isVideo)
        remotePath = getattr(self._task, "remotePath", "") or self._task.name
        return Path(remotePath).suffix.lower() in _VIDEO_EXTS

    def _refreshButtons(self, names=None) -> None:
        super()._refreshButtons(names)
        self._hideLocalOnlyButtons()
        playable = self._isPlayableVideo()
        self.playButton.setVisible(playable)
        self.openWithButton.setVisible(playable)
        # Keep toggleButton enabled for non-completed or seedable NAS tasks
        if self._task.status == TaskStatus.COMPLETED:
            self.toggleButton.setVisible(bool(self._task.canSeed))
        else:
            self.toggleButton.setVisible(True)

    def _refreshIcon(self) -> None:
        """Render file-type icon without touching the local filesystem."""
        ext = Path(self._task.name).suffix.lower()
        if ext == self._lastIconExt and not self.iconLabel.pixmap().isNull():
            return
        self._lastIconExt = ext

        icon = _iconForFileName(self._task.name)
        pixmap = QPixmap(48, 48)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        bg = QColor(255, 255, 255, 18) if isDarkTheme() else QColor(0, 0, 0, 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(4, 4, 40, 40), 10, 10)
        icon.render(painter, QRectF(14, 14, 20, 20).toRect())
        painter.end()

        self.iconLabel.setPixmap(pixmap)
        self.iconLabel.setFixedSize(48, 48)

    def _resolveActionService(self):
        """Prefer MergedTaskServiceProxy (from self or parent TaskPage), fallback to pack.client."""
        if hasattr(self._taskService, "nasClient") or hasattr(self._taskService, "_nasClient"):
            return self._taskService
        p = self.parentWidget()
        while p is not None:
            svc = getattr(p, "_taskService", None)
            if svc is not None and (hasattr(svc, "nasClient") or hasattr(svc, "_nasClient")):
                return svc
            p = p.parentWidget()
        return None

    def _resolvePackAndClient(self):
        packById = getattr(self._featureService, "packById", None)
        pack = packById("fnos_pack") if callable(packById) else None
        if pack is None:
            packMap = getattr(self._featureService, "_packByPackId", None)
            pack = packMap.get("fnos_pack") if isinstance(packMap, dict) else None
        client = getattr(pack, "client", None) if pack is not None else None
        return pack, client

    def _submitClientCall(self, coro) -> None:
        _, client = self._resolvePackAndClient()
        if client is not None and hasattr(client, "runAsync"):
            client.runAsync(coro, owner=self)

    def _onToggleClicked(self) -> None:
        proxy = self._resolveActionService()
        if proxy is not None:
            if self._task.isSeeding:
                proxy.stopSeeding(self._task)
            elif self._task.status == TaskStatus.COMPLETED:
                proxy.startSeeding(self._task)
            elif self._task.status == TaskStatus.RUNNING:
                proxy.pause(self._task)
            else:
                proxy.start(self._task)
            self.refresh(force=True)
            return

        _, client = self._resolvePackAndClient()
        remoteId = getattr(self._task, "remoteId", "")
        if client is None or not remoteId:
            return
        if self._task.status == TaskStatus.RUNNING:
            self._submitClientCall(client.pauseTask(remoteId))
        else:
            self._submitClientCall(client.resumeTask(remoteId))

    def _onDeleteClicked(self) -> None:
        dialog = MessageBox(
            self.tr("删除 NAS 任务"),
            self.tr("确定要删除飞牛 NAS 上的任务「{0}」吗？").format(self._task.name),
            self.window(),
        )
        deleteFiles = CheckBox(self.tr("同时删除 NAS 上已下载的文件"))
        deleteFiles.setChecked(cfg.shouldDeleteFilesOnRemove.value)
        dialog.textLayout.addWidget(deleteFiles)
        if dialog.exec():
            shouldDelete = deleteFiles.isChecked()
            cfg.set(cfg.shouldDeleteFilesOnRemove, shouldDelete)
            proxy = self._resolveActionService()
            if proxy is not None:
                proxy.delete(self._task, shouldDelete)
            else:
                _, client = self._resolvePackAndClient()
                remoteId = getattr(self._task, "remoteId", "")
                if client is not None and remoteId:
                    self._submitClientCall(client.deleteTask(remoteId, deleteFile=shouldDelete))
        dialog.deleteLater()

    def _onRedownloadClicked(self) -> None:
        proxy = self._resolveActionService()
        if proxy is not None:
            proxy.redownload(self._task)
            return
        _, client = self._resolvePackAndClient()
        remoteId = getattr(self._task, "remoteId", "")
        if client is not None and remoteId:
            self._submitClientCall(client.redownloadTask(remoteId))

    def _resolveClient(self):
        proxy = self._resolveActionService()
        if proxy is not None:
            client = getattr(proxy, "nasClient", None) or getattr(proxy, "_nasClient", None)
            if client is not None:
                return client
        _, client = self._resolvePackAndClient()
        return client

    def _onPlayClicked(self) -> None:
        client = self._resolveClient()
        remoteId = getattr(self._task, "remoteId", "")
        if client is None or not remoteId:
            return
        playerUrlFn = getattr(client, "playerUrl", None)
        url = playerUrlFn(remoteId) if callable(playerUrlFn) else ""
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _onCopyStreamUrlClicked(self) -> None:
        client = self._resolveClient()
        remoteId = getattr(self._task, "remoteId", "")
        if client is None or not remoteId:
            return
        streamUrlFn = getattr(client, "streamUrl", None)
        url = streamUrlFn(remoteId) if callable(streamUrlFn) else ""
        if url:
            self._copyText(url)

    def _customPlayerPath(self) -> str:
        pack, _ = self._resolvePackAndClient()
        config = getattr(pack, "config", None)
        item = getattr(config, "customPlayerPath", None)
        return str(getattr(item, "value", "") or "").strip()

    def _detectPlayers(self) -> list[dict[str, str]]:
        from .client import detectLocalPlayers
        return detectLocalPlayers(self._customPlayerPath())

    def _launchExternalPlayer(self, playerPath: str, playerName: str) -> None:
        from .client import launchExternalPlayer

        client = self._resolveClient()
        remoteId = getattr(self._task, "remoteId", "")
        if client is None or not remoteId:
            return
        streamUrlFn = getattr(client, "streamUrl", None)
        url = streamUrlFn(remoteId) if callable(streamUrlFn) else ""
        if not url:
            return
        try:
            launchExternalPlayer(playerPath, url)
        except Exception as exc:
            InfoBar.error(
                self.tr("无法启动 {0}").format(playerName),
                str(exc),
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )

    def _schedulePickCustomPlayer(self) -> None:
        """Defer native QFileDialog until RoundMenu fully closes and releases popup grab."""
        parentWin = self.window()
        pack, _ = self._resolvePackAndClient()
        client = self._resolveClient()
        remoteId = getattr(self._task, "remoteId", "")
        initial = self._customPlayerPath()
        title = self.tr("选择本地视频播放器")
        fileFilter = self.tr("播放器程序 (*.exe);;所有文件 (*)") if sys.platform == "win32" else self.tr("所有文件 (*)")

        def _openDialog() -> None:
            dialogParent = parentWin
            try:
                if dialogParent is not None and not dialogParent.isVisible():
                    dialogParent = None
            except RuntimeError:
                dialogParent = None

            chosen, _ = QFileDialog.getOpenFileName(
                dialogParent,
                title,
                initial,
                fileFilter,
            )
            if not chosen or not chosen.strip():
                return
            chosen = chosen.strip()

            config = getattr(pack, "config", None)
            item = getattr(config, "customPlayerPath", None)
            if item is not None:
                cfg.set(item, chosen)

            if client is None or not remoteId:
                return
            streamUrlFn = getattr(client, "streamUrl", None)
            url = streamUrlFn(remoteId) if callable(streamUrlFn) else ""
            if not url:
                return
            from .client import launchExternalPlayer
            try:
                launchExternalPlayer(chosen, url)
            except Exception as exc:
                try:
                    if dialogParent is not None:
                        InfoBar.error(
                            f"无法启动 {Path(chosen).stem or chosen}",
                            str(exc),
                            duration=4000,
                            position=InfoBarPosition.BOTTOM_RIGHT,
                            parent=dialogParent,
                        )
                except RuntimeError:
                    pass

        QTimer.singleShot(0, _openDialog)

    def _onPickCustomPlayerClicked(self) -> None:
        self._schedulePickCustomPlayer()

    def _populateOpenWithMenu(self, menu: RoundMenu, *, includeBrowserLabel: str | None = None) -> None:
        players = self._detectPlayers()
        for player in players:
            name = str(player.get("name") or "")
            path = str(player.get("path") or "")
            if not path:
                continue
            act = Action(FluentIcon.VIDEO, self.tr("使用 {0} 打开").format(name or Path(path).stem), menu)
            act.triggered.connect(lambda _=False, p=path, n=name: self._launchExternalPlayer(p, n))
            menu.addAction(act)
        if players:
            menu.addSeparator()

        browserAct = Action(
            FluentIcon.GLOBE if includeBrowserLabel else FluentIcon.PLAY,
            includeBrowserLabel or self.tr("在浏览器中在线播放"),
            menu,
        )
        browserAct.triggered.connect(self._onPlayClicked)
        menu.addAction(browserAct)

        pickAct = Action(FluentIcon.FOLDER_ADD, self.tr("选择其他本地播放器..."), menu)
        pickAct.triggered.connect(lambda _=False: self._schedulePickCustomPlayer())
        menu.addAction(pickAct)

        copyStreamAction = Action(FluentIcon.LINK, self.tr("复制流媒体播放链接"), menu)
        copyStreamAction.triggered.connect(self._onCopyStreamUrlClicked)
        menu.addAction(copyStreamAction)

    def _showOpenWithMenu(self) -> None:
        menu = RoundMenu(parent=self.window())
        self._populateOpenWithMenu(menu, includeBrowserLabel=self.tr("在浏览器中在线播放"))
        menu.exec(self.openWithButton.mapToGlobal(QPoint(0, self.openWithButton.height())))

    def createContextMenu(self) -> RoundMenu:
        menu = RoundMenu(parent=self.window())

        if self._isPlayableVideo():
            playAction = Action(FluentIcon.PLAY, self.tr("在线播放"), menu)
            playAction.triggered.connect(self._onPlayClicked)
            menu.addAction(playAction)

            for player in self._detectPlayers():
                name = str(player.get("name") or "")
                path = str(player.get("path") or "")
                if not path:
                    continue
                act = Action(FluentIcon.VIDEO, self.tr("使用 {0} 打开").format(name or Path(path).stem), menu)
                act.triggered.connect(lambda _=False, p=path, n=name: self._launchExternalPlayer(p, n))
                menu.addAction(act)

            pickAct = Action(FluentIcon.FOLDER_ADD, self.tr("选择其他本地播放器..."), menu)
            pickAct.triggered.connect(lambda _=False: self._schedulePickCustomPlayer())
            menu.addAction(pickAct)

            copyStreamAction = Action(FluentIcon.LINK, self.tr("复制流媒体播放链接"), menu)
            copyStreamAction.triggered.connect(self._onCopyStreamUrlClicked)
            menu.addAction(copyStreamAction)
            menu.addSeparator()

        if self._task.status == TaskStatus.RUNNING:
            toggleAction = Action(FluentIcon.PAUSE, self.tr("暂停任务"), self)
        else:
            toggleAction = Action(FluentIcon.PLAY, self.tr("继续下载"), self)
        toggleAction.triggered.connect(self._onToggleClicked)
        menu.addAction(toggleAction)

        redownload = Action(FluentIcon.UPDATE, self.tr("重新下载"), self)
        redownload.triggered.connect(self._onRedownloadClicked)
        menu.addAction(redownload)
        menu.addSeparator()

        copyUrl = Action(FluentIcon.COPY, self.tr("复制下载链接"), self)
        copyUrl.triggered.connect(lambda: self._copyText(self._task.url))
        menu.addAction(copyUrl)

        remotePath = getattr(self._task, "remotePath", "") or str(getattr(self._task, "outputFolder", "") or "")
        if remotePath:
            copyPath = Action(FluentIcon.FOLDER, self.tr("复制 NAS 保存路径"), self)
            copyPath.triggered.connect(lambda: self._copyText(remotePath))
            menu.addAction(copyPath)

        menu.addSeparator()
        deleteAction = Action(FluentIcon.DELETE, self.tr("删除任务"), self)
        deleteAction.triggered.connect(self._onDeleteClicked)
        menu.addAction(deleteAction)
        return menu

    @staticmethod
    def _copyText(text: str) -> None:
        app = QApplication.instance()
        listener = getattr(app, "clipboardListener", None)
        if listener is not None:
            listener.setText(text)
        else:
            QApplication.clipboard().setText(text)

    def _matchNameText(self, pos: QPoint) -> bool:
        return False

    def _matchInfoText(self, pos: QPoint) -> bool:
        return False

    def mouseDoubleClickEvent(self, e) -> None:
        e.accept()

    def _canDrag(self) -> bool:
        return False
