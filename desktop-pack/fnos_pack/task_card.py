from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QPainter, QPixmap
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

from .task import VIDEO_EXTENSIONS, MergedTaskServiceProxy, NasTask

if TYPE_CHECKING:
    from app.models.task import Task
    from app.services.category_service import CategoryService
    from app.services.feature_service import FeatureService
    from app.services.task_service import TaskService


_AUDIO_EXTS = frozenset({".mp3", ".flac", ".aac", ".m4a", ".ogg", ".opus", ".wav", ".wma"})
_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".avif"})
_ARCHIVE_EXTS = frozenset({".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz", ".iso"})
_APP_EXTS = frozenset({".exe", ".msi", ".dmg", ".pkg", ".apk", ".deb", ".rpm", ".appimage"})


def _iconForFileName(name: str) -> FluentIcon:
    suffix = Path(name).suffix.lower()
    if suffix in VIDEO_EXTENSIONS:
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
    """Compact 18x18 cloud icon badge (single-server) or 18px pill with server name (multi-server)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._serverLabel = ""
        self._displayText = ""
        self._badgeFont = QFont(self.font())
        self._badgeFont.setPixelSize(11)
        self.setFixedSize(18, 18)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.installEventFilter(ToolTipFilter(self))

    def setServerLabel(self, label: str) -> None:
        clean = str(label or "").strip()
        if clean == self._serverLabel:
            return
        self._serverLabel = clean
        if not clean:
            self._displayText = ""
            self.setFixedSize(18, 18)
        else:
            fm = QFontMetrics(self._badgeFont)
            self._displayText = fm.elidedText(clean, Qt.TextElideMode.ElideRight, 96)
            textWidth = fm.horizontalAdvance(self._displayText)
            self.setFixedSize(4 + 12 + 3 + textWidth + 5, 18)
        self.update()

    def serverLabel(self) -> str:
        return self._serverLabel

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
            | QPainter.RenderHint.TextAntialiasing
        )
        accent = themeColor()
        bg = QColor(accent.red(), accent.green(), accent.blue(), 42 if isDarkTheme() else 28)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bg)
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 4.0, 4.0)

        if not self._displayText:
            iconRect = QRectF(3.0, 3.0, 12.0, 12.0)
            FluentIcon.CLOUD.render(painter, iconRect.toRect(), fill=accent.name())
            return

        iconRect = QRectF(4.0, 3.0, 12.0, 12.0)
        FluentIcon.CLOUD.render(painter, iconRect.toRect(), fill=accent.name())
        painter.setFont(self._badgeFont)
        painter.setPen(accent)
        textRect = QRectF(19.0, 0.0, max(0.0, self.width() - 24.0), float(self.height()))
        painter.drawText(textRect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._displayText)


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
        self._lastBadgeKey: tuple[bool, str, str, str] | None = None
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
        pack, client = self._resolvePackAndClient()
        isMulti = bool(pack is not None and pack.cluster.isMultiServer)

        task: NasTask = self._task  # type: ignore[assignment]
        serverName = task.serverName or task.nasHostname or task.nasHost or "NAS"
        addr = client.endpoint.baseUrl if client is not None else task.nasHost
        remotePath = task.remotePath or str(task.outputFolder or "")

        badgeKey = (isMulti, serverName, addr, remotePath)
        if badgeKey == self._lastBadgeKey:
            return
        self._lastBadgeKey = badgeKey

        self.nasBadge.setServerLabel(serverName if isMulti else "")

        header = f"NAS ({serverName})" + (f" {addr}" if addr and addr != serverName else "")
        if remotePath:
            tip = self.tr("{0}\n保存路径: {1}").format(header, remotePath)
        else:
            tip = header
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

    def _isPlayableVideo(self) -> bool:
        task: NasTask = self._task  # type: ignore[assignment]
        return task.isCompleted and task.isVideo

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

    def _resolveActionService(self) -> MergedTaskServiceProxy | None:
        return self._taskService if isinstance(self._taskService, MergedTaskServiceProxy) else None

    def _resolvePackAndClient(self):
        pack = self._featureService.packById("fnos_pack")
        if pack is None:
            return None, None
        serverId = self._task.serverId.strip()
        client = pack.cluster.clientById(serverId) if serverId else None
        return pack, client or pack.cluster.activeClient

    def _resolveClient(self):
        _, client = self._resolvePackAndClient()
        if client is not None:
            return client
        proxy = self._resolveActionService()
        if proxy is not None:
            serverId = self._task.serverId.strip()
            return (proxy.nasCluster.clientById(serverId) if serverId else None) or proxy.nasCluster.activeClient
        return None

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

        client = self._resolveClient()
        remoteId = self._task.remoteId
        if client is None or not remoteId:
            return
        coro = client.pauseTask(remoteId) if self._task.status == TaskStatus.RUNNING else client.resumeTask(remoteId)
        client.runAsync(coro, owner=self)

    def _onDeleteClicked(self) -> None:
        serverLabel = self._task.serverName or self._task.nasHostname or "NAS"
        dialog = MessageBox(
            self.tr("删除 NAS 任务"),
            self.tr('确定要删除 {0} 上的任务 "{1}" 吗？').format(serverLabel, self._task.name),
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
                client = self._resolveClient()
                if client is not None and self._task.remoteId:
                    client.runAsync(client.deleteTask(self._task.remoteId, deleteFile=shouldDelete), owner=self)
        dialog.deleteLater()

    def _onRedownloadClicked(self) -> None:
        proxy = self._resolveActionService()
        if proxy is not None:
            proxy.redownload(self._task)
            return
        client = self._resolveClient()
        if client is not None and self._task.remoteId:
            client.runAsync(client.redownloadTask(self._task.remoteId), owner=self)

    def _withStreamToken(self, callback) -> None:
        client = self._resolveClient()
        remoteId = self._task.remoteId
        if client is None or not remoteId:
            return
        client.runAsync(
            client.fetchStreamToken(remoteId),
            done=lambda st: callback(client, remoteId, st if isinstance(st, str) and st else None),
            failed=lambda _: callback(client, remoteId, None),
            owner=self,
        )

    def _onPlayClicked(self) -> None:
        def _open(client, remoteId: str, st: str | None) -> None:
            url = client.playerUrl(remoteId, streamToken=st)
            if url:
                QDesktopServices.openUrl(QUrl(url))

        self._withStreamToken(_open)

    def _onCopyStreamUrlClicked(self) -> None:
        def _copy(client, remoteId: str, st: str | None) -> None:
            url = client.streamUrl(remoteId, streamToken=st)
            if url:
                self._copyText(url)

        self._withStreamToken(_copy)

    def _customPlayerPath(self) -> str:
        pack, _ = self._resolvePackAndClient()
        if pack is None:
            return ""
        return str(pack.config.customPlayerPath.value or "").strip()

    def _detectPlayers(self) -> list[dict[str, str]]:
        from .client import detectLocalPlayers
        return detectLocalPlayers(self._customPlayerPath())

    @staticmethod
    def _launchStreamInPlayer(
        client,
        remoteId: str,
        playerPath: str,
        playerName: str,
        parentWin: QWidget | None,
        owner: QWidget | None = None,
    ) -> None:
        from .client import launchExternalPlayer

        def _doLaunch(st: str | None) -> None:
            url = client.streamUrl(remoteId, streamToken=st)
            if not url:
                return
            try:
                launchExternalPlayer(playerPath, url)
            except Exception as exc:
                try:
                    if parentWin is not None:
                        InfoBar.error(
                            f"无法启动 {playerName}",
                            str(exc),
                            duration=4000,
                            position=InfoBarPosition.BOTTOM_RIGHT,
                            parent=parentWin,
                        )
                except RuntimeError:
                    pass

        client.runAsync(
            client.fetchStreamToken(remoteId),
            done=lambda st: _doLaunch(st if isinstance(st, str) and st else None),
            failed=lambda _: _doLaunch(None),
            owner=owner,
        )

    def _launchExternalPlayer(self, playerPath: str, playerName: str) -> None:
        client = self._resolveClient()
        remoteId = self._task.remoteId
        if client is None or not remoteId:
            return
        self._launchStreamInPlayer(client, remoteId, playerPath, playerName, self.window(), owner=self)

    def _schedulePickCustomPlayer(self) -> None:
        """Defer native QFileDialog until RoundMenu fully closes and releases popup grab."""
        parentWin = self.window()
        pack, _ = self._resolvePackAndClient()
        client = self._resolveClient()
        remoteId = self._task.remoteId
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

            if pack is not None:
                cfg.set(pack.config.customPlayerPath, chosen)
            from .client import invalidateLocalPlayersCache
            invalidateLocalPlayersCache()

            if client is None or not remoteId:
                return
            NasTaskCard._launchStreamInPlayer(
                client, remoteId, chosen, Path(chosen).stem or chosen, dialogParent
            )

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
