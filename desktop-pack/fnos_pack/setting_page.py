from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QCoreApplication, QRectF, QSignalBlocker, QSize, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    CaptionLabel,
    ComboBox,
    FluentIcon,
    IndeterminateProgressRing,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    ListWidget,
    MessageBox,
    MessageBoxBase,
    PasswordLineEdit,
    PrimaryPushButton,
    PrimaryPushSettingCard,
    PushButton,
    PushSettingCard,
    SettingCard,
    SpinBox,
    SubtitleLabel,
    SwitchButton,
    ToolButton,
    ToolTipFilter,
)

from app.config.cfg import cfg
from app.format import toReadableSize
from app.view.components.install_button import InstallButton
from app.view.components.scroll_area import FastScrollArea, PAGE_MARGIN
from app.view.components.setting_card_group import (
    CollapsibleSettingCardGroup,
    SettingGroupNav,
    groupsIn,
)
from app.view.components.setting_cards import addCardWidget
from app.view.pages.task_page import EmptyStatusWidget

if TYPE_CHECKING:
    pass


_EXCLUDED_PACK_FIELD_KEYWORDS = (
    "folder", "path", "dir", "file", "cookie", "executable", "binary",
)

_PACK_TITLES: dict[str, str] = {
    "bili": "哔哩哔哩",
    "bilibili": "哔哩哔哩",
    "ytdlp": "YouTube / 视频网站",
    "yt_dlp": "YouTube / 视频网站",
    "bt": "BitTorrent / 磁力",
    "bittorrent": "BitTorrent / 磁力",
    "ed2k": "eD2k / eMule",
    "m3u8": "M3U8 / 直播下载",
    "ffmpeg": "FFmpeg 视频合并",
    "ftp": "FTP / SFTP",
    "github": "GitHub 加速",
    "huggingface": "HuggingFace 镜像",
    "arxiv": "arXiv 论文",
    "wrapped_link": "聚合链接解析",
    "zip": "压缩包在线解压",
    "http": "HTTP / HTTPS",
}

_FIELD_TITLES: dict[str, str] = {
    "defaultQuality": "默认视频画质",
    "videoCodec": "优先视频编码",
    "preferCodec": "优先视频编码",
    "defaultAudioQuality": "默认音频音质",
    "audioQuality": "默认音频音质",
    "danmakuFormat": "弹幕下载格式",
    "downloadCover": "默认下载封面",
    "shouldDownloadCover": "默认下载封面",
    "shouldEmbedMetadata": "嵌入元数据",
    "shouldEmbedChapters": "嵌入章节信息",
    "shouldEmbedThumbnail": "嵌入封面缩略图",
    "shouldEmbedSubtitles": "嵌入字幕",
    "subtitleLanguages": "默认字幕语言",
    "mergeFormat": "合并封装格式",
    "outputFormat": "输出格式",
    "container": "封装容器格式",
    "mirror": "镜像站点",
    "mirrorSite": "镜像站点",
    "mirrorUrl": "镜像地址",
    "enableMirror": "启用镜像加速",
    "isMirrorEnabled": "启用镜像加速",
    "enableDht": "启用 DHT 网络",
    "enableLsd": "启用本地节点发现 (LSD)",
    "enableUtp": "启用 uTP 协议",
    "enableSequentialDownload": "顺序下载",
    "encryptionMode": "协议加密模式",
    "listenPort": "监听端口",
    "maxConnections": "最大连接数",
    "maxUploadSpeed": "最大上传限速",
    "seedingRatioLimit": "分享率上限 (%)",
    "seedingTimeLimit": "做种时长上限 (分钟)",
    "threadCount": "下载线程数",
    "concurrentDownloads": "并发分片数",
    "checkSegmentsCount": "校验分片数",
    "delAfterDone": "合并后删除临时分片",
    "autoSelect": "自动选择最佳流",
    "liveRealTimeMerge": "直播实时合并",
    "useProxy": "使用代理",
    "timeout": "超时时间 (秒)",
    "retryCount": "失败重试次数",
    "userAgent": "自定义 User-Agent",
    "referer": "默认 Referer",
    "sessdata": "SESSDATA 登录凭据",
}


def _isExcludedPackField(field: dict[str, Any]) -> bool:
    ftype = str(field.get("type") or "").lower()
    if ftype == "folder":
        return True
    key = str(field.get("key") or "").lower()
    cfgKey = str(field.get("cfgKey") or "").lower()
    return any(kw in key or kw in cfgKey for kw in _EXCLUDED_PACK_FIELD_KEYWORDS)


def _friendlyPackTitle(packId: str, rawName: str = "") -> str:
    pid = packId.strip().lower()
    if pid in _PACK_TITLES:
        return _PACK_TITLES[pid]
    if rawName and not rawName.endswith("Pack"):
        return rawName
    return packId


def _friendlyFieldTitle(key: str) -> str:
    if key in _FIELD_TITLES:
        return _FIELD_TITLES[key]
    words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key).replace("_", " ").strip()
    return words[:1].upper() + words[1:] if words else key


def _platformLabel(platform: Any) -> str:
    return "Docker NAS" if str(platform or "").strip().lower() == "docker" else "飞牛 fnOS"


_STATUS_DOT_CACHE: dict[str, QIcon] = {}


def serverStatusDotIcon(client: Any) -> QIcon:
    """Return a crisp vector-antialiased 8px status dot QIcon (12x12 @2x)."""
    if client is not None and bool(getattr(client, "isConnected", False)):
        key, colorHex = "connected", "#22C55E"
    elif client is not None and (
        bool(getattr(client, "isConnecting", False)) or bool(getattr(client, "isReconnecting", False))
    ):
        key, colorHex = "connecting", "#F59E0B"
    else:
        key, colorHex = "disconnected", "#8E95A2"

    cached = _STATUS_DOT_CACHE.get(key)
    if cached is not None:
        return cached

    pix = QPixmap(24, 24)
    pix.setDevicePixelRatio(2.0)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(colorHex))
    painter.drawEllipse(QRectF(2.0, 2.0, 8.0, 8.0))
    painter.end()

    icon = QIcon(pix)
    _STATUS_DOT_CACHE[key] = icon
    return icon


def _runtimeIcon(runtime: dict[str, Any]) -> FluentIcon:
    iconName = str(runtime.get("icon") or "").strip().upper()
    if iconName and hasattr(FluentIcon, iconName):
        return getattr(FluentIcon, iconName)
    name = str(runtime.get("name") or "").lower()
    if "ffmpeg" in name:
        return FluentIcon.VIDEO
    if "kelpie" in name:
        return getattr(FluentIcon, "BOOK_SHELF", FluentIcon.SHARE)
    if "m3u8" in name:
        return getattr(FluentIcon, "MEDIA", FluentIcon.VIDEO)
    if "yt" in name:
        return FluentIcon.GLOBE
    return FluentIcon.APPLICATION


class NasFolderDialog(MessageBoxBase):
    """Remote NAS directory browser backed by NasClient.fetchRoots() and listDir()."""

    def __init__(
        self,
        client: Any,
        coroutineRunner: Any,
        initialPath: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._client = client
        self._runner = coroutineRunner
        self._currentPath = initialPath.strip()
        self._parentPath: str | None = None
        self._roots: list[dict[str, Any]] = []

        self.titleLabel = SubtitleLabel(self.tr("选择 NAS 下载目录"), self)
        self.rootCombo = ComboBox(self)
        self.upButton = ToolButton(FluentIcon.UP, self)
        self.refreshButton = ToolButton(FluentIcon.SYNC, self)
        self.spinner = IndeterminateProgressRing(self, start=False)
        self.pathLabel = CaptionLabel(self._currentPath or self.tr("正在加载..."), self)
        self.dirList = ListWidget(self)
        self.statusLabel = CaptionLabel("", self)

        self._initWidget()
        self._initLayout()
        self._bind()
        self._loadRoots()

    def _initWidget(self) -> None:
        self.widget.setMinimumWidth(520)
        self.yesButton.setText(self.tr("选择此目录"))
        self.cancelButton.setText(self.tr("取消"))

        self.upButton.setToolTip(self.tr("上级目录"))
        self.upButton.installEventFilter(ToolTipFilter(self.upButton))
        self.upButton.setEnabled(False)

        self.refreshButton.setToolTip(self.tr("刷新"))
        self.refreshButton.installEventFilter(ToolTipFilter(self.refreshButton))

        self.spinner.setFixedSize(18, 18)
        self.spinner.setStrokeWidth(2)
        self.spinner.setCustomBackgroundColor(QColor(0, 0, 0, 28), QColor(255, 255, 255, 36))
        self.spinner.hide()

        self.dirList.setMinimumHeight(260)
        self.statusLabel.hide()

    def _initLayout(self) -> None:
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        toolbar.addWidget(self.rootCombo, 1)
        toolbar.addWidget(self.upButton)
        toolbar.addWidget(self.refreshButton)
        toolbar.addWidget(self.spinner)

        self.viewLayout.addWidget(self.titleLabel)
        self.viewLayout.addLayout(toolbar)
        self.viewLayout.addWidget(self.pathLabel)
        self.viewLayout.addWidget(self.dirList)
        self.viewLayout.addWidget(self.statusLabel)

    def _bind(self) -> None:
        self.rootCombo.currentIndexChanged.connect(self._onRootChanged)
        self.upButton.clicked.connect(self._onUpClicked)
        self.refreshButton.clicked.connect(lambda: self._loadDir(self._currentPath))
        self.dirList.itemDoubleClicked.connect(self._onItemDoubleClicked)

    def selectedPath(self) -> str:
        item = self.dirList.currentItem()
        if item is not None:
            path = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(path, str) and path:
                return path
        return self._currentPath

    def _setLoading(self, loading: bool) -> None:
        if loading:
            self.spinner.start()
            self.spinner.show()
        else:
            self.spinner.stop()
            self.spinner.hide()
        self.refreshButton.setEnabled(not loading)
        self.rootCombo.setEnabled(not loading)

    def _loadRoots(self) -> None:
        self._setLoading(True)
        self._client.runAsync(
            self._client.fetchRoots(),
            done=self._onRootsLoaded,
            failed=self._onLoadFailed,
            owner=self,
        )

    def _onRootsLoaded(self, result: Any) -> None:
        roots = result.get("roots", []) if isinstance(result, dict) else (result or [])
        defaultRoot = (
            (result.get("defaultRoot") or result.get("defaultFolder") or "")
            if isinstance(result, dict)
            else getattr(self._client, "defaultRoot", "")
        )
        self._roots = list(roots)
        self.rootCombo.blockSignals(True)
        self.rootCombo.clear()
        for root in self._roots:
            name = root.get("label") or root.get("name") or root.get("path", "")
            free = root.get("freeBytes")
            label = f"{name} ({toReadableSize(free)} 可用)" if isinstance(free, (int, float)) and free > 0 else str(name)
            self.rootCombo.addItem(label, userData=root.get("path", ""))
        self.rootCombo.blockSignals(False)

        target = self._currentPath or defaultRoot or (self._roots[0]["path"] if self._roots else "")
        if target:
            self._syncRootSelection(target)
            self._loadDir(target)
        else:
            self._setLoading(False)
            self.statusLabel.setText(self.tr("NAS 未配置可用的共享目录"))
            self.statusLabel.show()

    def _syncRootSelection(self, path: str) -> None:
        self.rootCombo.blockSignals(True)
        for idx in range(self.rootCombo.count()):
            rootPath = self.rootCombo.itemData(idx)
            if rootPath and (path == rootPath or path.startswith(rootPath.rstrip("/") + "/")):
                self.rootCombo.setCurrentIndex(idx)
                break
        self.rootCombo.blockSignals(False)

    def _onRootChanged(self, index: int) -> None:
        if index < 0:
            return
        rootPath = self.rootCombo.itemData(index)
        if rootPath:
            self._loadDir(rootPath)

    def _onUpClicked(self) -> None:
        if self._parentPath:
            self._loadDir(self._parentPath)

    def _onItemDoubleClicked(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(path, str) and path:
            self._loadDir(path)

    def _loadDir(self, path: str) -> None:
        self._setLoading(True)
        self.statusLabel.hide()
        self._client.runAsync(
            self._client.listDir(path),
            done=self._onDirLoaded,
            failed=self._onLoadFailed,
            owner=self,
        )

    def _onDirLoaded(self, data: Any) -> None:
        self._setLoading(False)
        if not isinstance(data, dict):
            return
        self._currentPath = str(data.get("path") or self._currentPath)
        self._parentPath = data.get("parent") or None
        self.upButton.setEnabled(bool(self._parentPath))

        freeBytes = data.get("freeBytes")
        suffix = f"（剩余 {toReadableSize(freeBytes)}）" if isinstance(freeBytes, (int, float)) and freeBytes > 0 else ""
        self.pathLabel.setText(f"{self._currentPath}{suffix}")
        self._syncRootSelection(self._currentPath)

        self.dirList.clear()
        entries = [e for e in (data.get("entries") or []) if e.get("isDir")]
        for entry in entries:
            item = QListWidgetItem(FluentIcon.FOLDER.icon(), str(entry.get("name", "")))
            item.setData(Qt.ItemDataRole.UserRole, entry.get("path", ""))
            item.setSizeHint(QSize(0, 34))
            self.dirList.addItem(item)

        if not entries:
            self.statusLabel.setText(self.tr("当前目录下没有子文件夹，可直接点击“选择此目录”"))
            self.statusLabel.show()

    def _onLoadFailed(self, error: Exception) -> None:
        self._setLoading(False)
        self.statusLabel.setText(self.tr("加载失败: {0}").format(str(error)))
        self.statusLabel.show()


class _RemoteRuntimeCard(SettingCard):
    """Native SettingCard mirroring GD3 RuntimeCard inside CollapsibleSettingCardGroup."""

    def __init__(
        self,
        runtime: dict[str, Any],
        onInstall,
        onCancel,
        onUninstall,
        parent: QWidget | None = None,
    ) -> None:
        self._runtimeId = str(runtime.get("id") or "")
        self._name = str(runtime.get("name") or self._runtimeId)
        self._isInstalling = False
        self._onInstall = onInstall
        self._onCancel = onCancel
        self._onUninstall = onUninstall

        title = self._formatTitle(runtime)
        super().__init__(_runtimeIcon(runtime), title, " ", parent)
        self.setFixedHeight(70)

        self._actionsWidget = QWidget(self)
        actionsLayout = QHBoxLayout(self._actionsWidget)
        actionsLayout.setContentsMargins(0, 0, 0, 0)
        actionsLayout.setSpacing(8)

        self.installButton = InstallButton(self._actionsWidget)
        self.deleteButton = ToolButton(FluentIcon.DELETE, self._actionsWidget)
        self.deleteButton.setToolTip(self.tr("卸载"))
        self.deleteButton.installEventFilter(ToolTipFilter(self.deleteButton))

        actionsLayout.addWidget(self.installButton)
        actionsLayout.addWidget(self.deleteButton)
        addCardWidget(self, self._actionsWidget)

        self.installButton.clicked.connect(self._onInstallButtonClicked)
        self.deleteButton.clicked.connect(self._onDeleteButtonClicked)
        self.updateState(runtime)

    @staticmethod
    def _formatTitle(runtime: dict[str, Any]) -> str:
        name = str(runtime.get("name") or runtime.get("id") or "")
        title = str(runtime.get("title") or "").strip()
        if title and title.lower() != name.lower():
            return f"{name} ({title})"
        return name or title

    def _onInstallButtonClicked(self) -> None:
        if self._isInstalling:
            self._onCancel(self._runtimeId)
        else:
            self._onInstall(self._runtimeId)

    def _onDeleteButtonClicked(self) -> None:
        dialog = MessageBox(
            self.tr("确认卸载"),
            self.tr("确定要从飞牛 NAS 卸载 {0} 吗？").format(self._name),
            self.window(),
        )
        confirmed = dialog.exec()
        dialog.deleteLater()
        if confirmed:
            self._onUninstall(self._runtimeId)

    def updateState(self, runtime: dict[str, Any]) -> None:
        self._name = str(runtime.get("name") or self._runtimeId)
        self.setTitle(self._formatTitle(runtime))

        desc = str(runtime.get("description") or "").strip()
        canInstall = bool(runtime.get("canInstall"))
        isInstalled = bool(runtime.get("isInstalled"))
        isAppManaged = bool(runtime.get("isAppManaged"))
        hasUpdate = bool(runtime.get("hasUpdate"))
        isInstalling = bool(runtime.get("isInstalling"))
        isBusy = bool(runtime.get("isBusy"))
        progress = int(runtime.get("progress") or 0)
        version = str(runtime.get("version") or "").strip()
        detail = str(runtime.get("detail") or "").strip()
        latest = str(runtime.get("latestVersion") or "").strip()
        error = runtime.get("error")

        self._isInstalling = isInstalling

        if isInstalling:
            if progress <= 0:
                self.setContent(self.tr("正在准备..."))
            elif progress < 100:
                self.setContent(self.tr("正在下载... {0}%").format(progress))
            else:
                self.setContent(self.tr("正在安装..."))
            self.installButton.setProgress(progress)
            self.installButton.setVisible(True)
            self.installButton.setEnabled(True)
            self.deleteButton.setVisible(False)
            return

        self.installButton.setProgress(None)

        if error:
            errMsg = str(error.get("message") if isinstance(error, dict) else error)
            self.setContent(self.tr("安装失败: {0}").format(errMsg))
        elif isBusy:
            self.setContent(self.tr("正在检测运行时..."))
        elif isInstalled:
            verPart = self.tr("版本: {0}").format(version) if version else self.tr("已安装")
            if detail:
                verPart = f"{verPart} | {detail}"
            if latest:
                verPart = f"{verPart}（{self.tr('最新: {0}').format(latest)}）"
            if not isAppManaged:
                verPart = f"{verPart}（{self.tr('系统自带')}）"
            self.setContent(verPart)
        else:
            self.setContent(
                self.tr("未安装") + (f"，{desc}" if desc else "")
            )

        if canInstall and not isInstalled:
            self.installButton.setText(self.tr("一键安装"))
            self.installButton.setVisible(True)
            self.installButton.setEnabled(not isBusy)
        elif canInstall and hasUpdate:
            self.installButton.setText(
                self.tr("更新到 {0}").format(latest) if latest else self.tr("更新")
            )
            self.installButton.setVisible(True)
            self.installButton.setEnabled(not isBusy)
        else:
            self.installButton.setVisible(False)

        self.deleteButton.setVisible(isInstalled and isAppManaged)
        self.deleteButton.setEnabled(not isBusy)


class NasSettingPage(QWidget):
    """Native GD3 SettingPage-style NAS Settings page with SettingGroupNav and search."""

    def __init__(self, pack: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pack = pack
        self._cluster = getattr(pack, "cluster", None)
        self._config = pack.config
        self._runner = pack.services.coroutineRunner if getattr(pack, "services", None) is not None else None
        self._deviceCards: list[SettingCard] = []
        self._runtimeCards: dict[str, _RemoteRuntimeCard] = {}
        self._remotePackGroups: list[CollapsibleSettingCardGroup] = []
        self._remotePackWidgets: dict[tuple[str, str], tuple[str, QWidget]] = {}
        self._packUisLoaded = False
        self._didAutoRefreshRuntimes = False

        self.scrollArea = FastScrollArea(self)
        self.container = QWidget(self.scrollArea)
        self.vBoxLayout = QVBoxLayout(self.container)
        self.vBoxLayout.addStretch(1)
        self.groupNav = SettingGroupNav(self.scrollArea, self)
        self.hBoxLayout = QHBoxLayout(self)

        self.emptyStatusWidget = EmptyStatusWidget(
            FluentIcon.SEARCH_MIRROR, self.tr("未找到匹配的设置项"), self
        )
        self.emptyStatusWidget.hide()

        self._initWidget()
        self._initConnectionGroup()
        self._initSyncGroup()
        self._initRuntimesGroup()
        self._initRemoteGeneralGroup()
        self._initUpdateGroup()
        self._initLayout()
        self._bind()

        self._refreshServerSelector()
        self._syncFromConfig()
        self._refreshConnectionBanner(self._client.isConnected, self._client.statusText)
        self._refreshPackUpdateCard()
        self.groupNav.refresh()

    @property
    def _client(self):
        if self._cluster is not None:
            return self._cluster.activeClient
        return self._pack.client

    def _activeProfile(self):
        if self._cluster is not None:
            return self._cluster.profileById(self._cluster.activeServerId)
        return getattr(self._client, "profile", None)

    def _activeServerId(self) -> str:
        if self._cluster is not None:
            return str(self._cluster.activeServerId or "")
        return str(getattr(self._client, "profileId", "") or "")

    def _isSyncPcSettingsEnabled(self) -> bool:
        prof = self._activeProfile()
        if prof is not None:
            return bool(getattr(prof, "syncPcSettings", True))
        return bool(self._config.syncPcSettings.value)

    def addSettingGroup(self, group: CollapsibleSettingCardGroup) -> None:
        self.vBoxLayout.insertWidget(self.vBoxLayout.count() - 1, group)

    def _initWidget(self) -> None:
        self.setObjectName("NasSettingPage")
        self.scrollArea.setWidget(self.container)
        self.scrollArea.setWidgetResizable(True)
        self.scrollArea.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scrollArea.enableTransparentBackground()

        rightMargin = max(0, PAGE_MARGIN - self.scrollArea.viewportMargins().right())
        self.vBoxLayout.setContentsMargins(PAGE_MARGIN, PAGE_MARGIN, rightMargin, PAGE_MARGIN)
        self.vBoxLayout.setSpacing(12)

    def _initConnectionGroup(self) -> None:
        self.connectionGroup = CollapsibleSettingCardGroup(
            self.tr("连接设置"), "fnos_connection", self.container
        )
        self.connectionGroup._setCollapsed(False, animate=False)

        # Multi-server selector card at the top of Connection group
        self.serverSelectCard = SettingCard(
            FluentIcon.CLOUD,
            self.tr("当前服务器"),
            self.tr("切换当前管理的服务器"),
            self.connectionGroup,
        )
        self._serverActionsWidget = QWidget(self.serverSelectCard)
        serverActionsLayout = QHBoxLayout(self._serverActionsWidget)
        serverActionsLayout.setContentsMargins(0, 0, 0, 0)
        serverActionsLayout.setSpacing(8)

        self.serverCombo = ComboBox(self._serverActionsWidget)
        self.serverCombo.setMinimumWidth(190)
        self.serverCombo.setIconSize(QSize(12, 12))
        self.addServerBtn = ToolButton(FluentIcon.ADD, self._serverActionsWidget)
        self.addServerBtn.setToolTip(self.tr("添加服务器"))
        self.addServerBtn.installEventFilter(ToolTipFilter(self.addServerBtn))
        self.deleteServerBtn = ToolButton(FluentIcon.DELETE, self._serverActionsWidget)
        self.deleteServerBtn.setToolTip(self.tr("删除当前服务器"))
        self.deleteServerBtn.installEventFilter(ToolTipFilter(self.deleteServerBtn))

        serverActionsLayout.addWidget(self.serverCombo, 0, Qt.AlignmentFlag.AlignVCenter)
        serverActionsLayout.addWidget(self.addServerBtn, 0, Qt.AlignmentFlag.AlignVCenter)
        serverActionsLayout.addWidget(self.deleteServerBtn, 0, Qt.AlignmentFlag.AlignVCenter)
        addCardWidget(self.serverSelectCard, self._serverActionsWidget)

        # Status & Connect / Pair card (native PrimaryPushSettingCard inside group)
        self.statusCard = PrimaryPushSettingCard(
            self.tr("立即连接"),
            FluentIcon.CLOUD,
            self.tr("未连接到 NAS"),
            self.tr("连接后可同步任务和远程下载"),
            self.connectionGroup,
        )
        self.connectButton = self.statusCard.button
        self.pairButton = PushButton(FluentIcon.FINGERPRINT, self.tr("一键配对"), self.statusCard)
        addCardWidget(self.statusCard, self.pairButton, before=self.statusCard.button, spacing=8)

        # Multi-network discovery card (LAN / Tailscale / EasyTier)
        self.scanCard = SettingCard(
            FluentIcon.SEARCH,
            self.tr("扫描设备"),
            self.tr("扫描局域网和组网内的 NAS 设备"),
            self.connectionGroup,
        )
        self._scanActionsWidget = QWidget(self.scanCard)
        scanActionsLayout = QHBoxLayout(self._scanActionsWidget)
        scanActionsLayout.setContentsMargins(0, 0, 0, 0)
        scanActionsLayout.setSpacing(8)

        self.scanSpinner = IndeterminateProgressRing(self._scanActionsWidget, start=False)
        self.scanSpinner.setFixedSize(18, 18)
        self.scanSpinner.setStrokeWidth(2)
        self.scanSpinner.setCustomBackgroundColor(QColor(0, 0, 0, 28), QColor(255, 255, 255, 36))
        self.scanSpinner.hide()

        self.scanButton = PushButton(self.tr("扫描"), self._scanActionsWidget)
        self.scanCard.button = self.scanButton

        scanActionsLayout.addWidget(self.scanSpinner, 0, Qt.AlignmentFlag.AlignVCenter)
        scanActionsLayout.addWidget(self.scanButton, 0, Qt.AlignmentFlag.AlignVCenter)
        addCardWidget(self.scanCard, self._scanActionsWidget)

        # Server display name
        self.nameCard = SettingCard(
            FluentIcon.EDIT,
            self.tr("服务器名称"),
            self.tr("用于区分不同的 NAS 设备"),
            self.connectionGroup,
        )
        self.nameEdit = LineEdit(self.nameCard)
        self.nameEdit.setMinimumWidth(220)
        self.nameEdit.setClearButtonEnabled(True)
        self.nameEdit.setPlaceholderText(self.tr("例如：客厅 fnOS / 群晖 Docker"))
        addCardWidget(self.nameCard, self.nameEdit)

        # Full URL / Host (supports http/https, port, subpath, IPv6, or bare IP)
        self.hostCard = SettingCard(
            FluentIcon.GLOBE,
            self.tr("服务器地址"),
            self.tr("填写 NAS 地址或 IP，支持 https 反代"),
            self.connectionGroup,
        )
        self.hostEdit = LineEdit(self.hostCard)
        self.hostEdit.setMinimumWidth(280)
        self.hostEdit.setClearButtonEnabled(True)
        self.hostEdit.setPlaceholderText("http://192.168.1.100:14371")
        addCardWidget(self.hostCard, self.hostEdit)

        # Token
        self.tokenCard = SettingCard(
            FluentIcon.FINGERPRINT,
            self.tr("配对令牌"),
            self.tr("在网页端设置中复制，或点击上方一键配对获取"),
            self.connectionGroup,
        )
        self.tokenEdit = PasswordLineEdit(self.tokenCard)
        self.tokenEdit.setMinimumWidth(240)
        self.tokenEdit.setClearButtonEnabled(True)
        self.tokenEdit.setPlaceholderText(self.tr("输入或一键配对获取"))
        addCardWidget(self.tokenCard, self.tokenEdit)

        # Allow self-signed HTTPS certificate
        self.insecureTlsCard = SettingCard(
            FluentIcon.DEVELOPER_TOOLS,
            self.tr("允许自签证书"),
            self.tr("使用自签 HTTPS 证书时开启"),
            self.connectionGroup,
        )
        self.insecureTlsSwitch = SwitchButton(self.insecureTlsCard)
        addCardWidget(self.insecureTlsCard, self.insecureTlsSwitch)

        # Optional SOCKS5 proxy (e.g. EasyTier --no-tun --socks5)
        self.socks5Card = SettingCard(
            FluentIcon.COMMAND_PROMPT,
            self.tr("SOCKS5 代理"),
            self.tr("留空直连，如 127.0.0.1:1080"),
            self.connectionGroup,
        )
        self.socks5Edit = LineEdit(self.socks5Card)
        self.socks5Edit.setMinimumWidth(220)
        self.socks5Edit.setClearButtonEnabled(True)
        self.socks5Edit.setPlaceholderText(self.tr("留空直连"))
        addCardWidget(self.socks5Card, self.socks5Edit)

        # Per-server Auto connect
        self.autoConnectCard = SettingCard(
            FluentIcon.SYNC,
            self.tr("启动时自动连接"),
            self.tr("启动软件时自动连接这台服务器"),
            self.connectionGroup,
        )
        self.autoConnectSwitch = SwitchButton(self.autoConnectCard)
        addCardWidget(self.autoConnectCard, self.autoConnectSwitch)

        # Global Default target (PC / any configured NAS)
        self.defaultTargetCard = SettingCard(
            FluentIcon.DOWNLOAD,
            self.tr("默认下载目标"),
            self.tr("新建任务时默认选中的下载设备"),
            self.connectionGroup,
        )
        self.targetCombo = ComboBox(self.defaultTargetCard)
        self.targetCombo.setMinimumWidth(180)
        addCardWidget(self.defaultTargetCard, self.targetCombo)

        self.connectionGroup.addSettingCards([
            self.serverSelectCard,
            self.statusCard,
            self.scanCard,
            self.nameCard,
            self.hostCard,
            self.tokenCard,
            self.insecureTlsCard,
            self.socks5Card,
            self.autoConnectCard,
            self.defaultTargetCard,
        ])
        self.addSettingGroup(self.connectionGroup)

    def _initSyncGroup(self) -> None:
        self.syncGroup = CollapsibleSettingCardGroup(
            self.tr("目录与同步"), "fnos_sync", self.container
        )
        self.syncGroup._setCollapsed(False, animate=False)

        self.defaultFolderCard = SettingCard(
            FluentIcon.FOLDER,
            self.tr("默认保存目录"),
            self.tr("未设置，将使用 NAS 默认目录"),
            self.syncGroup,
        )
        self.browseFolderBtn = PushButton(FluentIcon.FOLDER, self.tr("浏览目录"), self.defaultFolderCard)
        self.refreshRootsBtn = ToolButton(FluentIcon.SYNC, self.defaultFolderCard)
        self.refreshRootsBtn.setToolTip(self.tr("刷新 NAS 根目录"))
        self.refreshRootsBtn.installEventFilter(ToolTipFilter(self.refreshRootsBtn))
        addCardWidget(self.defaultFolderCard, self.browseFolderBtn, spacing=8)
        addCardWidget(self.defaultFolderCard, self.refreshRootsBtn, spacing=8)

        self.syncPcSettingsCard = SettingCard(
            FluentIcon.SYNC,
            self.tr("同步本机设置"),
            self.tr("自动同步线程、限速和画质等选项，不同步路径和代理"),
            self.syncGroup,
        )
        self.syncPcSettingsSwitch = SwitchButton(self.syncPcSettingsCard)
        addCardWidget(self.syncPcSettingsCard, self.syncPcSettingsSwitch)

        self.syncActionCard = PrimaryPushSettingCard(
            self.tr("立即同步"),
            FluentIcon.UPDATE,
            self.tr("手动同步设置"),
            self.tr("连接后将自动同步本机设置"),
            self.syncGroup,
        )
        self.syncNowButton = self.syncActionCard.button

        self.syncGroup.addSettingCards([
            self.defaultFolderCard,
            self.syncPcSettingsCard,
            self.syncActionCard,
        ])
        self.addSettingGroup(self.syncGroup)

    def _initRuntimesGroup(self) -> None:
        self.runtimesGroup = CollapsibleSettingCardGroup(
            self.tr("外部运行时"), "fnos_runtimes", self.container
        )
        self.runtimesGroup._setCollapsed(False, animate=False)

        self.runtimesSummaryCard = SettingCard(
            FluentIcon.APPLICATION,
            self.tr("运行时状态"),
            self.tr("正在获取 NAS 运行时状态..."),
            self.runtimesGroup,
        )
        self.refreshRuntimesBtn = ToolButton(FluentIcon.SYNC, self.runtimesSummaryCard)
        self.refreshRuntimesBtn.setToolTip(self.tr("刷新状态"))
        self.refreshRuntimesBtn.installEventFilter(ToolTipFilter(self.refreshRuntimesBtn))
        addCardWidget(self.runtimesSummaryCard, self.refreshRuntimesBtn)

        self.runtimesGroup.addSettingCard(self.runtimesSummaryCard)
        self.runtimesGroup.hide()
        self.addSettingGroup(self.runtimesGroup)

    def _initRemoteGeneralGroup(self) -> None:
        self.remoteGeneralGroup = CollapsibleSettingCardGroup(
            self.tr("NAS 下载设置"), "fnos_remote_general", self.container
        )
        self.remoteGeneralGroup._setCollapsed(False, animate=False)

        self.remotePreBlockCard = SettingCard(
            FluentIcon.CLOUD, self.tr("预分配线程数"), self.tr("NAS 单个下载任务默认预分配线程数 (1-256)"),
            self.remoteGeneralGroup,
        )
        self.remotePreBlockSpin = SpinBox(self.remotePreBlockCard)
        self.remotePreBlockSpin.setRange(1, 256)
        self.remotePreBlockSpin.setMinimumWidth(140)
        addCardWidget(self.remotePreBlockCard, self.remotePreBlockSpin)

        self.remoteMaxTaskCard = SettingCard(
            FluentIcon.TRAIN, self.tr("最大同时任务数"), self.tr("NAS 上最多同时运行的下载任务数"),
            self.remoteGeneralGroup,
        )
        self.remoteMaxTaskSpin = SpinBox(self.remoteMaxTaskCard)
        self.remoteMaxTaskSpin.setRange(1, 64)
        self.remoteMaxTaskSpin.setMinimumWidth(140)
        addCardWidget(self.remoteMaxTaskCard, self.remoteMaxTaskSpin)

        self.remoteSpeedLimitEnableCard = SettingCard(
            FluentIcon.SPEED_OFF, self.tr("启用下载限速"), self.tr("限制 NAS 端的全局下载速度"),
            self.remoteGeneralGroup,
        )
        self.remoteSpeedLimitSwitch = SwitchButton(self.remoteSpeedLimitEnableCard)
        addCardWidget(self.remoteSpeedLimitEnableCard, self.remoteSpeedLimitSwitch)

        self.remoteSpeedLimitCard = SettingCard(
            FluentIcon.SPEED_HIGH, self.tr("下载限速"), self.tr("开启限速时生效的速率上限（KB/s）"),
            self.remoteGeneralGroup,
        )
        self.remoteSpeedLimitSpin = SpinBox(self.remoteSpeedLimitCard)
        self.remoteSpeedLimitSpin.setRange(0, 1024 * 1024)
        self.remoteSpeedLimitSpin.setSingleStep(512)
        self.remoteSpeedLimitSpin.setSuffix(" KB/s")
        self.remoteSpeedLimitSpin.setMinimumWidth(180)
        addCardWidget(self.remoteSpeedLimitCard, self.remoteSpeedLimitSpin)

        self.remoteAutoSpeedUpCard = SettingCard(
            FluentIcon.SPEED_HIGH, self.tr("自动提速"), self.tr("实时检测线程效率并自动增加线程数"),
            self.remoteGeneralGroup,
        )
        self.remoteAutoSpeedUpSwitch = SwitchButton(self.remoteAutoSpeedUpCard)
        addCardWidget(self.remoteAutoSpeedUpCard, self.remoteAutoSpeedUpSwitch)

        self.remoteVerifySslCard = SettingCard(
            FluentIcon.DEVELOPER_TOOLS, self.tr("验证 SSL 证书"), self.tr("下载 HTTPS 资源时验证服务器证书"),
            self.remoteGeneralGroup,
        )
        self.remoteVerifySslSwitch = SwitchButton(self.remoteVerifySslCard)
        addCardWidget(self.remoteVerifySslCard, self.remoteVerifySslSwitch)

        self.remoteProxyCard = SettingCard(
            FluentIcon.GLOBE, self.tr("代理服务器"), self.tr("Off / Auto 或 http://host:port / socks5://host:port"),
            self.remoteGeneralGroup,
        )
        self.remoteProxyEdit = LineEdit(self.remoteProxyCard)
        self.remoteProxyEdit.setMinimumWidth(220)
        self.remoteProxyEdit.setClearButtonEnabled(True)
        self.remoteProxyEdit.setPlaceholderText("Off")
        addCardWidget(self.remoteProxyCard, self.remoteProxyEdit)

        self.remoteGeneralGroup.addSettingCards([
            self.remotePreBlockCard,
            self.remoteMaxTaskCard,
            self.remoteSpeedLimitEnableCard,
            self.remoteSpeedLimitCard,
            self.remoteAutoSpeedUpCard,
            self.remoteVerifySslCard,
            self.remoteProxyCard,
        ])
        self.remoteGeneralGroup.hide()
        self.addSettingGroup(self.remoteGeneralGroup)

    def _initUpdateGroup(self) -> None:
        self.updateGroup = CollapsibleSettingCardGroup(
            self.tr("版本与更新"), "fnos_update", self.container
        )
        self.updateGroup._setCollapsed(False, animate=False)

        updater = getattr(self._pack, "updater", None)
        curVer = str(getattr(updater, "currentVersion", "") or "")
        self.updateCard = SettingCard(
            FluentIcon.UPDATE,
            self.tr("NAS 功能包更新"),
            self.tr("当前版本: v{0}").format(curVer) if curVer else self.tr("检查 NAS 功能包新版本"),
            self.updateGroup,
        )
        self._updateActionsWidget = QWidget(self.updateCard)
        updateActionsLayout = QHBoxLayout(self._updateActionsWidget)
        updateActionsLayout.setContentsMargins(0, 0, 0, 0)
        updateActionsLayout.setSpacing(8)

        self.releaseNotesBtn = PushButton(FluentIcon.CHAT, self.tr("更新日志"), self._updateActionsWidget)
        self.releaseNotesBtn.hide()
        self.updateActionBtn = PrimaryPushButton(self.tr("检查更新"), self._updateActionsWidget)

        updateActionsLayout.addWidget(self.releaseNotesBtn, 0, Qt.AlignmentFlag.AlignVCenter)
        updateActionsLayout.addWidget(self.updateActionBtn, 0, Qt.AlignmentFlag.AlignVCenter)
        addCardWidget(self.updateCard, self._updateActionsWidget)

        self.updateGroup.addSettingCard(self.updateCard)
        self.addSettingGroup(self.updateGroup)

    def _initLayout(self) -> None:
        self.hBoxLayout.setContentsMargins(0, 0, 0, 0)
        self.hBoxLayout.setSpacing(0)
        self.hBoxLayout.addWidget(self.groupNav)
        self.hBoxLayout.addWidget(self.scrollArea, 1)

    def _bind(self) -> None:
        self.serverCombo.currentIndexChanged.connect(self._onServerSelected)
        self.addServerBtn.clicked.connect(self._onAddServerClicked)
        self.deleteServerBtn.clicked.connect(self._onDeleteServerClicked)

        self.statusCard.clicked.connect(self._onConnectClicked)
        self.pairButton.clicked.connect(self._onPairClicked)
        self.scanButton.clicked.connect(self._onScanClicked)

        self.nameEdit.editingFinished.connect(self._saveName)
        self.hostEdit.editingFinished.connect(self._saveHost)
        self.tokenEdit.editingFinished.connect(self._saveToken)
        self.insecureTlsSwitch.checkedChanged.connect(self._saveInsecureTls)
        self.socks5Edit.editingFinished.connect(self._saveSocks5)
        self.autoConnectSwitch.checkedChanged.connect(self._saveAutoConnect)
        self.targetCombo.currentIndexChanged.connect(self._saveDefaultTarget)

        self.browseFolderBtn.clicked.connect(self._onBrowseFolderClicked)
        self.refreshRootsBtn.clicked.connect(self._onRefreshRootsClicked)

        self.syncActionCard.clicked.connect(self._onSyncNowClicked)
        self.syncPcSettingsSwitch.checkedChanged.connect(self._onSyncModeChanged)
        self.refreshRuntimesBtn.clicked.connect(self._onRefreshRuntimesClicked)
        self.updateActionBtn.clicked.connect(self._onUpdateActionClicked)
        self.releaseNotesBtn.clicked.connect(self._onReleaseNotesClicked)

        updater = getattr(self._pack, "updater", None)
        if updater is not None and hasattr(updater, "changed"):
            updater.changed.connect(self._onPackUpdateChanged)
            self.destroyed.connect(lambda *_, u=updater: self._disconnectUpdater(u))

        self.remotePreBlockSpin.valueChanged.connect(lambda v: self._commitRemoteSetting("preBlockNum", int(v)))
        self.remoteMaxTaskSpin.valueChanged.connect(lambda v: self._commitRemoteSetting("maxTaskNum", int(v)))
        self.remoteSpeedLimitSwitch.checkedChanged.connect(lambda c: self._commitRemoteSetting("isSpeedLimitEnabled", bool(c)))
        self.remoteSpeedLimitSpin.valueChanged.connect(lambda v: self._commitRemoteSetting("speedLimitation", int(v) * 1024))
        self.remoteAutoSpeedUpSwitch.checkedChanged.connect(lambda c: self._commitRemoteSetting("autoSpeedUp", bool(c)))
        self.remoteVerifySslSwitch.checkedChanged.connect(lambda c: self._commitRemoteSetting("shouldVerifySsl", bool(c)))
        self.remoteProxyEdit.editingFinished.connect(
            lambda: self._commitRemoteSetting("proxyServer", self.remoteProxyEdit.text().strip() or "Off")
        )

        if self._cluster is not None:
            self._cluster.serversChanged.connect(self._refreshServerSelector)
            self._cluster.activeServerChanged.connect(self._onActiveServerChanged)
            self._cluster.connectionChanged.connect(self._onClusterConnectionChanged)
            self._cluster.runtimesChanged.connect(self._onClusterRuntimesChanged)
            self._cluster.remoteSettingsChanged.connect(self._onClusterRemoteSettingsChanged)
            self._cluster.remotePackSettingsChanged.connect(self._onClusterRemotePackSettingsChanged)
            self._cluster.pcSettingsSynced.connect(self._onClusterPcSettingsSynced)
        else:
            self._client.connectionChanged.connect(self._refreshConnectionBanner)
            if hasattr(self._client, "runtimesChanged"):
                self._client.runtimesChanged.connect(self._renderRuntimes)
            if hasattr(self._client, "remoteSettingsChanged"):
                self._client.remoteSettingsChanged.connect(self._renderRemoteSettings)
            if hasattr(self._client, "remotePackSettingsChanged"):
                self._client.remotePackSettingsChanged.connect(self._renderRemotePackSettings)
            if hasattr(self._client, "pcSettingsSynced"):
                self._client.pcSettingsSynced.connect(self._refreshSyncSummary)

        # Keep left SettingGroupNav synced to the last visible group when scrolled to the bottom
        bar = self.scrollArea.verticalScrollBar()
        bar.valueChanged.connect(self._syncNavAtBottom)
        bar.rangeChanged.connect(self._syncNavAtBottom)

    # ── Native SettingPage search integration ──

    @property
    def searchPlaceholder(self) -> str:
        return self.tr("搜索 NAS 设置")

    def setSearchText(self, text: str) -> None:
        query = text.strip()
        if not query:
            for group in groupsIn(self.vBoxLayout):
                group.setSearchText("")
            self._refreshSectionVisibility()
            self.emptyStatusWidget.hide()
            return

        hasMatch = False
        allowed = self._allowedGroups()
        for group in groupsIn(self.vBoxLayout):
            if group not in allowed:
                group.hide()
                continue
            group.setSearchText(query)
            hasMatch = hasMatch or not group.isHidden()

        self.emptyStatusWidget.setVisible(not hasMatch)
        if not hasMatch:
            self.emptyStatusWidget.adjustSize()
            self._refreshEmptyWidgetGeometry()
        self.groupNav.refresh()

    def _allowedGroups(self) -> set[CollapsibleSettingCardGroup]:
        connected = bool(self._client.isConnected)
        syncOn = self._isSyncPcSettingsEnabled()
        groups: set[CollapsibleSettingCardGroup] = {
            self.connectionGroup,
            self.syncGroup,
            self.updateGroup,
        }
        if connected:
            groups.add(self.runtimesGroup)
            if not syncOn:
                groups.add(self.remoteGeneralGroup)
                groups.update(self._remotePackGroups)
        return groups

    def _refreshEmptyWidgetGeometry(self) -> None:
        navWidth = self.groupNav.width()
        self.emptyStatusWidget.move(
            navWidth + (self.width() - navWidth - self.emptyStatusWidget.width()) // 2,
            (self.height() - self.emptyStatusWidget.height()) // 2,
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.emptyStatusWidget.isVisible():
            self._refreshEmptyWidgetGeometry()

    def showEvent(self, event) -> None:
        self.groupNav.refresh()
        self._syncNavAtBottom()
        super().showEvent(event)

    def _syncNavAtBottom(self, *_) -> None:
        bar = self.scrollArea.verticalScrollBar()
        if bar.maximum() <= 0 or bar.value() < bar.maximum() - 4:
            return
        lastVisibleRow = -1
        for i in range(self.groupNav.count()):
            if not self.groupNav.item(i).isHidden():
                lastVisibleRow = i
        if lastVisibleRow >= 0:
            self.groupNav._selectRow(lastVisibleRow)

    # ── Multi-server management & cluster event routing ──

    def _refreshServerSelector(self) -> None:
        if self._cluster is None:
            self.serverSelectCard.hide()
            return
        profiles = list(self._cluster.profiles)
        activeId = self._cluster.activeServerId
        with QSignalBlocker(self.serverCombo):
            self.serverCombo.clear()
            for prof in profiles:
                client = self._cluster.clientById(prof.id)
                self.serverCombo.addItem(
                    prof.displayName,
                    icon=serverStatusDotIcon(client),
                    userData=prof.id,
                )
            idx = self.serverCombo.findData(activeId)
            if idx >= 0:
                self.serverCombo.setCurrentIndex(idx)
        self.deleteServerBtn.setEnabled(len(profiles) > 1)
        self._refreshTargetCombo()

    def _refreshTargetCombo(self) -> None:
        with QSignalBlocker(self.targetCombo):
            self.targetCombo.clear()
            self.targetCombo.addItem(self.tr("PC 本地"), userData="pc")
            if self._cluster is not None:
                for prof in self._cluster.profiles:
                    self.targetCombo.addItem(prof.displayName, userData=prof.id)
                resolver = getattr(self._config, "resolveDefaultTarget", None)
                current = resolver(self._cluster.profiles) if callable(resolver) else str(self._config.defaultTarget.value or "pc")
            else:
                self.targetCombo.addItem(self.tr("飞牛 NAS"), userData="nas")
                current = str(self._config.defaultTarget.value or "pc")
            idx = self.targetCombo.findData(current)
            self.targetCombo.setCurrentIndex(idx if idx >= 0 else 0)

    def _onServerSelected(self, index: int) -> None:
        if index < 0 or self._cluster is None:
            return
        serverId = str(self.serverCombo.itemData(index) or "")
        if serverId and serverId != self._cluster.activeServerId:
            self._cluster.setActiveServer(serverId)

    def _onAddServerClicked(self) -> None:
        if self._cluster is None:
            return
        self._cluster.addServer(select=True)
        self.hostEdit.setFocus()

    def _onDeleteServerClicked(self) -> None:
        if self._cluster is None or len(self._cluster.profiles) <= 1:
            return
        prof = self._activeProfile()
        name = prof.displayName if prof is not None else self._activeServerId()
        dialog = MessageBox(
            self.tr("删除服务器"),
            self.tr('确定要删除服务器 "{0}" 的配置吗？不会影响 NAS 上的已下载文件。').format(name),
            self.window(),
        )
        confirmed = dialog.exec()
        dialog.deleteLater()
        if confirmed and prof is not None:
            self._cluster.removeServer(prof.id)

    def _onActiveServerChanged(self, _serverId: str) -> None:
        self._packUisLoaded = False
        self._didAutoRefreshRuntimes = False
        self._clearDeviceCards()
        for rid in list(self._runtimeCards):
            card = self._runtimeCards.pop(rid)
            self.runtimesGroup.cardLayout.removeWidget(card)
            card.deleteLater()
        for group in self._remotePackGroups:
            self.vBoxLayout.removeWidget(group)
            group.deleteLater()
        self._remotePackGroups.clear()
        self._remotePackWidgets.clear()

        self._refreshServerSelector()
        self._syncFromConfig()
        self._refreshConnectionBanner(self._client.isConnected, self._client.statusText)

    def _onClusterConnectionChanged(self, serverId: str, connected: bool, statusText: str) -> None:
        self._refreshServerSelector()
        if serverId == self._activeServerId():
            self._refreshConnectionBanner(connected, statusText)

    def _onClusterRuntimesChanged(self, serverId: str, runtimes: list[dict[str, Any]]) -> None:
        if serverId == self._activeServerId():
            self._renderRuntimes(runtimes)

    def _onClusterRemoteSettingsChanged(self, serverId: str, settings: dict[str, Any]) -> None:
        if serverId == self._activeServerId():
            self._renderRemoteSettings(settings)

    def _onClusterRemotePackSettingsChanged(self, serverId: str, packSettings: dict[str, Any]) -> None:
        if serverId == self._activeServerId():
            self._renderRemotePackSettings(packSettings)

    def _onClusterPcSettingsSynced(self, serverId: str, summary: dict[str, Any]) -> None:
        if serverId == self._activeServerId():
            self._refreshSyncSummary(summary)

    # ── Config sync & connection banner ──

    def _syncFromConfig(self) -> None:
        prof = self._activeProfile()
        if prof is not None:
            with QSignalBlocker(self.nameEdit):
                self.nameEdit.setText(str(prof.name or ""))
            with QSignalBlocker(self.hostEdit):
                self.hostEdit.setText(str(prof.url or ""))
            with QSignalBlocker(self.tokenEdit):
                self.tokenEdit.setText(str(prof.token or ""))
            with QSignalBlocker(self.insecureTlsSwitch):
                self.insecureTlsSwitch.setChecked(bool(prof.allowInsecureTls))
            with QSignalBlocker(self.socks5Edit):
                self.socks5Edit.setText(str(prof.socks5Proxy or ""))
            with QSignalBlocker(self.autoConnectSwitch):
                self.autoConnectSwitch.setChecked(bool(prof.autoConnect))
            with QSignalBlocker(self.syncPcSettingsSwitch):
                self.syncPcSettingsSwitch.setChecked(bool(prof.syncPcSettings))
        else:
            with QSignalBlocker(self.nameEdit):
                self.nameEdit.setText(str(self._config.hostname.value or ""))
            with QSignalBlocker(self.hostEdit):
                host = str(self._config.host.value or "").strip()
                port = int(self._config.port.value or 14371)
                self.hostEdit.setText(f"http://{host}:{port}" if host and "://" not in host else host)
            with QSignalBlocker(self.tokenEdit):
                self.tokenEdit.setText(str(self._config.token.value or ""))
            with QSignalBlocker(self.insecureTlsSwitch):
                self.insecureTlsSwitch.setChecked(False)
            with QSignalBlocker(self.socks5Edit):
                self.socks5Edit.setText("")
            with QSignalBlocker(self.autoConnectSwitch):
                self.autoConnectSwitch.setChecked(bool(self._config.autoConnect.value))
            with QSignalBlocker(self.syncPcSettingsSwitch):
                self.syncPcSettingsSwitch.setChecked(bool(self._config.syncPcSettings.value))

        self._refreshTargetCombo()
        self._refreshFolderLabel()

    def _updateActiveProfile(self, **fields: Any) -> None:
        if self._cluster is not None:
            sid = self._activeServerId()
            if sid:
                self._cluster.updateServer(sid, **fields)

    def _saveName(self) -> None:
        name = self.nameEdit.text().strip()
        self._updateActiveProfile(name=name)
        if self._cluster is None:
            cfg.set(self._config.hostname, name)

    def _saveHost(self) -> None:
        raw = self.hostEdit.text().strip()
        self._updateActiveProfile(url=raw)
        if self._cluster is None:
            cfg.set(self._config.host, raw)

    def _saveToken(self) -> None:
        tok = self.tokenEdit.text().strip()
        self._updateActiveProfile(token=tok)
        if self._cluster is None:
            cfg.set(self._config.token, tok)

    def _saveInsecureTls(self, checked: bool) -> None:
        self._updateActiveProfile(allowInsecureTls=bool(checked))

    def _saveSocks5(self) -> None:
        proxy = self.socks5Edit.text().strip()
        self._updateActiveProfile(socks5Proxy=proxy)

    def _saveAutoConnect(self, checked: bool) -> None:
        self._updateActiveProfile(autoConnect=bool(checked))
        if self._cluster is None:
            cfg.set(self._config.autoConnect, bool(checked))

    def _saveDefaultTarget(self, index: int) -> None:
        data = self.targetCombo.itemData(index)
        if isinstance(data, str) and data:
            cfg.set(self._config.defaultTarget, data)

    def _refreshFolderLabel(self) -> None:
        prof = self._activeProfile()
        folder = (
            (str(prof.lastFolder or "").strip() if prof is not None else "")
            or str(getattr(self._client, "lastFolder", "") or "").strip()
            or getattr(self._client, "defaultRoot", "")
        )
        self.defaultFolderCard.setContent(folder or self.tr("未设置，将使用 NAS 默认目录"))

    def _refreshConnectionBanner(self, connected: bool, statusText: str) -> None:
        isConnecting = bool(getattr(self._client, "isConnecting", False))
        isReconnecting = bool(getattr(self._client, "isReconnecting", False))
        endpoint = getattr(self._client, "endpoint", None)
        addrText = endpoint.baseUrl if endpoint is not None and endpoint.host else self.hostEdit.text().strip()
        if connected:
            platformLabel = _platformLabel(getattr(self._client, "remotePlatform", "fnos"))
            prof = self._activeProfile()
            name = (
                (prof.displayName if prof is not None and prof.name else "")
                or getattr(self._client, "hostname", "")
                or addrText
                or platformLabel
            )
            self.statusCard.setTitle(self.tr("已连接到 {0}").format(name))
            detail = f"{platformLabel} ({addrText})" if addrText else platformLabel
            if statusText and statusText != "已连接":
                detail = f"{detail}，{statusText}"
            self.statusCard.setContent(detail)
            self.connectButton.setText(self.tr("断开连接"))
        elif isConnecting:
            self.statusCard.setTitle(self.tr("正在连接 NAS..."))
            self.statusCard.setContent(statusText or addrText)
            self.connectButton.setText(self.tr("停止连接"))
        elif isReconnecting:
            self.statusCard.setTitle(self.tr("连接失败，等待重连"))
            self.statusCard.setContent(statusText or self.tr("正在等待自动重试"))
            self.connectButton.setText(self.tr("立即重试"))
        else:
            self.statusCard.setTitle(self.tr("未连接到 NAS"))
            self.statusCard.setContent(statusText or self.tr("连接后可同步任务和远程下载"))
            self.connectButton.setText(self.tr("立即连接"))

        self.browseFolderBtn.setEnabled(connected)
        self.refreshRootsBtn.setEnabled(connected)
        self.syncNowButton.setEnabled(connected)
        self._syncFromConfig()
        self._refreshSectionVisibility()
        if connected:
            self._refreshSyncSummary(getattr(self._client, "lastSyncSummary", None))
            self._renderRuntimes(getattr(self._client, "runtimes", []) or [])
            self._renderRemoteSettings(getattr(self._client, "remoteSettings", {}) or {})
            if not self._isSyncPcSettingsEnabled():
                self._loadRemotePackUis()
        else:
            self._packUisLoaded = False
            self._didAutoRefreshRuntimes = False

    def _saveCurrentForm(self) -> None:
        name = self.nameEdit.text().strip()
        url = self.hostEdit.text().strip()
        token = self.tokenEdit.text().strip()
        socks5 = self.socks5Edit.text().strip()
        allowInsecureTls = bool(self.insecureTlsSwitch.isChecked())
        autoConnect = bool(self.autoConnectSwitch.isChecked())
        if self._cluster is not None:
            self._updateActiveProfile(
                name=name,
                url=url,
                token=token,
                socks5Proxy=socks5,
                allowInsecureTls=allowInsecureTls,
                autoConnect=autoConnect,
            )
        else:
            cfg.set(self._config.hostname, name)
            cfg.set(self._config.host, url)
            cfg.set(self._config.token, token)
            cfg.set(self._config.autoConnect, autoConnect)

    def _onConnectClicked(self) -> None:
        if self._client.isConnected or bool(getattr(self._client, "isConnecting", False)):
            self._client.runAsync(self._client.disconnect(), owner=self)
            return
        self._saveCurrentForm()
        url = self.hostEdit.text().strip()
        if not url:
            InfoBar.warning(
                self.tr("请先填写服务器地址"),
                self.tr("可输入完整 URL / IP，或点击“扫描网络”自动发现"),
                duration=3000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )
            return
        self._client.runAsync(
            self._client.connect(),
            failed=lambda err: InfoBar.error(
                self.tr("连接失败"),
                str(err),
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            ),
            owner=self,
        )

    def _onPairClicked(self) -> None:
        self._saveCurrentForm()
        url = self.hostEdit.text().strip()
        if not url:
            InfoBar.warning(
                self.tr("请先填写服务器地址"),
                self.tr("请先扫描或输入 NAS 的局域网 IP / 完整 URL"),
                duration=3000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )
            return

        self.pairButton.setEnabled(False)
        self.pairButton.setText(self.tr("等待 NAS 批准..."))
        InfoBar.info(
            self.tr("已发送配对请求"),
            self.tr("请在 NAS WebUI 弹出的审批对话框中点击“批准连接”"),
            duration=8000,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=self.window(),
        )
        self._client.runAsync(
            self._client.requestPair(
                url,
                allowInsecureTls=self.insecureTlsSwitch.isChecked(),
                socks5Proxy=self.socks5Edit.text().strip(),
            ),
            done=self._onPairFinished,
            failed=self._onPairFailed,
            owner=self,
        )

    def _onPairFinished(self, result: Any) -> None:
        self.pairButton.setEnabled(True)
        self.pairButton.setText(self.tr("一键配对"))
        if isinstance(result, dict) and result.get("approved"):
            self._syncFromConfig()
            InfoBar.success(
                self.tr("配对成功"),
                self.tr("已自动保存 Token 并连接到 {0}").format(result.get("hostname") or self.hostEdit.text().strip()),
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )
        else:
            reason = result.get("reason") if isinstance(result, dict) else None
            InfoBar.warning(
                self.tr("配对未通过"),
                str(reason or self.tr("NAS 端拒绝了配对请求或等待超时")),
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )

    def _onPairFailed(self, error: Exception) -> None:
        self.pairButton.setEnabled(True)
        self.pairButton.setText(self.tr("一键配对"))
        InfoBar.error(
            self.tr("配对请求失败"),
            str(error),
            duration=4000,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=self.window(),
        )

    def _clearDeviceCards(self) -> None:
        for card in self._deviceCards:
            self.connectionGroup.cardLayout.removeWidget(card)
            card.deleteLater()
        self._deviceCards.clear()

    def _onScanClicked(self) -> None:
        self.scanButton.setEnabled(False)
        self.scanButton.setText(self.tr("扫描中..."))
        self.scanSpinner.start()
        self.scanSpinner.show()
        if self._cluster is not None and hasattr(self._cluster, "discoverServers"):
            coro = self._cluster.discoverServers(timeout=2.5)
        elif hasattr(self._client, "discoverServers"):
            coro = self._client.discoverServers(timeout=2.5)
        else:
            coro = self._client.discoverLan(timeout=1.5)
        self._client.runAsync(
            coro,
            done=self._onScanFinished,
            failed=self._onScanFailed,
            owner=self,
        )

    def _onScanFinished(self, devices: list[dict[str, Any]]) -> None:
        self.scanButton.setEnabled(True)
        self.scanButton.setText(self.tr("扫描"))
        self.scanSpinner.stop()
        self.scanSpinner.hide()
        self._clearDeviceCards()

        if not devices:
            InfoBar.warning(
                self.tr("未发现 NAS 设备"),
                self.tr("请确认 NAS 端已开启 PC 桌面端互联，或检查局域网和组网状态"),
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )
            return

        insertPos = self.connectionGroup.cardLayout.indexOf(self.scanCard) + 1
        for device in devices:
            network = str(device.get("network") or "LAN").strip() or "LAN"
            platform = str(device.get("platform") or "fnos").strip().lower()
            platformLabel = _platformLabel(platform)
            defaultName = "Docker NAS" if platform == "docker" else "fnOS NAS"
            hostname = str(device.get("hostname") or device.get("host") or defaultName)
            host = str(device.get("host") or device.get("ip") or "")
            port = int(device.get("port") or 14371)
            version = str(device.get("version") or "")
            latMs = device.get("latMs")

            parts = [network, platformLabel, f"{host}:{port}"]
            if version:
                parts.append(f"v{version}")
            if isinstance(latMs, (int, float)) and latMs > 0:
                parts.append(f"{latMs:.0f}ms")
            subtitle = " | ".join(parts)

            card = PushSettingCard(
                self.tr("填入当前"),
                FluentIcon.CLOUD,
                self.tr("发现设备: {0}").format(hostname),
                subtitle,
                self.connectionGroup,
            )
            if self._cluster is not None:
                addBtn = PushButton(FluentIcon.ADD, self.tr("新增服务器"), card)
                addCardWidget(card, addBtn, before=card.button, spacing=8)
                addBtn.clicked.connect(lambda _=False, d=device: self._onDeviceAddAsNew(d))

            card.clicked.connect(lambda _=False, d=device: self._onDeviceSelected(d))
            self.connectionGroup.addSettingCard(card)
            # Re-position right below scanCard inside the same group
            self.connectionGroup.cardLayout.removeWidget(card)
            self.connectionGroup.cardLayout.insertWidget(insertPos, card)
            insertPos += 1
            self._deviceCards.append(card)

    def _onScanFailed(self, error: Exception) -> None:
        self.scanButton.setEnabled(True)
        self.scanButton.setText(self.tr("扫描"))
        self.scanSpinner.stop()
        self.scanSpinner.hide()
        InfoBar.error(
            self.tr("扫描失败"),
            str(error),
            duration=4000,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=self.window(),
        )

    @staticmethod
    def _deviceUrl(device: dict[str, Any]) -> str:
        rawUrl = str(device.get("url") or "").strip()
        if rawUrl:
            return rawUrl
        host = str(device.get("host") or device.get("ip") or "").strip()
        port = int(device.get("port") or 14371)
        if not host:
            return ""
        if ":" in host and not host.startswith("["):
            return f"http://[{host}]:{port}"
        return f"http://{host}:{port}"

    def _onDeviceSelected(self, device: dict[str, Any]) -> None:
        url = self._deviceUrl(device)
        hostname = str(device.get("hostname") or "").strip()
        platform = str(device.get("platform") or "fnos").strip().lower()
        remoteServerId = str(device.get("serverId") or "").strip()
        activeProf = self._activeProfile()
        isBlankSlot = activeProf is not None and not str(activeProf.url or "").strip() and not str(activeProf.token or "").strip()

        updates: dict[str, Any] = {}
        if url:
            self.hostEdit.setText(url)
            updates["url"] = url
        if hostname:
            if not self.nameEdit.text().strip():
                self.nameEdit.setText(hostname)
                updates["name"] = hostname
        if platform in ("fnos", "docker"):
            updates["platform"] = platform
        if remoteServerId and activeProf is not None:
            activeProf.serverId = remoteServerId
        if isBlankSlot:
            updates["autoConnect"] = True
            with QSignalBlocker(self.autoConnectSwitch):
                self.autoConnectSwitch.setChecked(True)
        if updates:
            self._updateActiveProfile(**updates)

        self._clearDeviceCards()
        InfoBar.success(
            self.tr("已填入 NAS 地址"),
            self.tr("{0}，请点击一键配对或立即连接").format(url),
            duration=3500,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=self.window(),
        )

    def _onDeviceAddAsNew(self, device: dict[str, Any]) -> None:
        if self._cluster is None:
            self._onDeviceSelected(device)
            return
        from .config import ServerProfile
        url = self._deviceUrl(device)
        hostname = str(device.get("hostname") or device.get("host") or "").strip()
        rawPlatform = str(device.get("platform") or "fnos").strip().lower()
        platform = rawPlatform if rawPlatform in ("fnos", "docker") else "fnos"
        remoteServerId = str(device.get("serverId") or "").strip()

        profiles = list(self._cluster.profiles)
        if (
            len(profiles) == 1
            and not str(profiles[0].url or "").strip()
            and not str(profiles[0].token or "").strip()
        ):
            slot = profiles[0]
            if remoteServerId:
                slot.serverId = remoteServerId
            self._cluster.updateServer(
                slot.id,
                name=hostname,
                url=url,
                platform=platform,
                autoConnect=True,
            )
            self._cluster.setActiveServer(slot.id)
            self._syncFromConfig()
            self._clearDeviceCards()
            displayName = hostname or slot.displayName
            InfoBar.success(
                self.tr("已配置服务器"),
                self.tr("{0} ({1})，请点击一键配对或立即连接").format(displayName, url),
                duration=3500,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )
            return

        prof = ServerProfile.fromDict({
            "name": hostname,
            "url": url,
            "platform": platform,
            "serverId": remoteServerId,
            "autoConnect": True,
        })
        self._cluster.addServer(prof, select=True)
        self._clearDeviceCards()
        InfoBar.success(
            self.tr("已新增服务器"),
            self.tr("{0} ({1})，请点击一键配对或立即连接").format(prof.displayName, url),
            duration=3500,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=self.window(),
        )

    def _onBrowseFolderClicked(self) -> None:
        if not self._client.isConnected:
            return
        prof = self._activeProfile()
        initial = (
            (str(prof.lastFolder or "").strip() if prof is not None else "")
            or getattr(self._client, "defaultRoot", "")
        )
        dialog = NasFolderDialog(self._client, self._runner, initialPath=initial, parent=self.window())
        if dialog.exec():
            chosen = dialog.selectedPath().strip()
            if chosen:
                self._updateActiveProfile(lastFolder=chosen)
                cfg.set(self._config.lastNasFolder, chosen)
                self._refreshFolderLabel()
        dialog.deleteLater()

    def _onRefreshRootsClicked(self) -> None:
        if not self._client.isConnected:
            return
        self._client.runAsync(
            self._client.fetchRoots(),
            done=lambda _: (
                self._refreshFolderLabel(),
                InfoBar.success(
                    self.tr("已刷新 NAS 目录"),
                    getattr(self._client, "defaultRoot", "") or "",
                    duration=2000,
                    position=InfoBarPosition.BOTTOM_RIGHT,
                    parent=self.window(),
                ),
            ),
            failed=lambda err: InfoBar.error(
                self.tr("刷新失败"),
                str(err),
                duration=3000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            ),
            owner=self,
        )

    # ── PC settings sync ──

    def _refreshSectionVisibility(self) -> None:
        connected = bool(self._client.isConnected)
        syncOn = self._isSyncPcSettingsEnabled()
        self.syncActionCard.setVisible(syncOn)
        self.runtimesGroup.setVisible(connected)
        showIndependent = connected and not syncOn
        self.remoteGeneralGroup.setVisible(showIndependent)
        for group in self._remotePackGroups:
            group.setVisible(showIndependent)
        self.groupNav.refresh()

    def _onSyncModeChanged(self, enabled: bool) -> None:
        self._updateActiveProfile(syncPcSettings=bool(enabled))
        if self._cluster is None:
            cfg.set(self._config.syncPcSettings, bool(enabled))
        self._refreshSectionVisibility()
        if not self._client.isConnected:
            return
        if enabled:
            self._onSyncNowClicked()
        else:
            self._renderRemoteSettings(getattr(self._client, "remoteSettings", {}) or {})
            self._loadRemotePackUis()

    def _onSyncNowClicked(self) -> None:
        if not self._client.isConnected:
            return
        self.syncNowButton.setEnabled(False)
        self._client.runAsync(
            self._client.syncSettingsFromPc(),
            done=self._onSyncDone,
            failed=self._onSyncFailed,
            owner=self,
        )

    def _onSyncDone(self, summary: Any) -> None:
        self.syncNowButton.setEnabled(self._client.isConnected)
        self._refreshSyncSummary(summary)
        if isinstance(summary, dict):
            InfoBar.success(
                self.tr("已同步 PC 设置到 NAS"),
                self._formatSyncSummary(summary),
                duration=3000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )

    def _onSyncFailed(self, error: Exception) -> None:
        self.syncNowButton.setEnabled(self._client.isConnected)
        InfoBar.error(
            self.tr("同步 PC 设置失败"),
            str(error),
            duration=4000,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=self.window(),
        )

    def _formatSyncSummary(self, summary: dict[str, Any]) -> str:
        generalCount = int(summary.get("generalCount") or 0)
        packOptionCount = int(summary.get("packOptionCount") or 0)
        updatedCount = int(summary.get("updatedCount") or 0)
        return self.tr("已同步 {0} 项通用设置与 {1} 项功能包选项（本次更新 {2} 项）").format(
            generalCount, packOptionCount, updatedCount
        )

    def _refreshSyncSummary(self, summary: Any) -> None:
        if isinstance(summary, dict) and summary:
            self.syncActionCard.setContent(self._formatSyncSummary(summary))
        else:
            self.syncActionCard.setContent(self.tr("连接 NAS 后将自动同步 PC 端设置"))

    # ── Remote NAS runtimes (inside runtimesGroup, zero floating cards) ──

    def _onRefreshRuntimesClicked(self) -> None:
        if not self._client.isConnected:
            return
        self._client.runAsync(
            self._client.refreshRuntimes(),
            done=lambda _: InfoBar.success(
                self.tr("已刷新 NAS 运行组件状态"),
                "",
                duration=2000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            ),
            failed=lambda err: InfoBar.error(
                self.tr("刷新组件失败"),
                str(err),
                duration=3500,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            ),
            owner=self,
        )

    def _renderRuntimes(self, runtimes: list[dict[str, Any]]) -> None:
        valid = [r for r in (runtimes or []) if isinstance(r, dict) and r.get("id")]
        seenIds = {str(r["id"]) for r in valid}

        for rid in list(self._runtimeCards):
            if rid not in seenIds:
                card = self._runtimeCards.pop(rid)
                self.runtimesGroup.cardLayout.removeWidget(card)
                card.deleteLater()

        for rt in valid:
            rid = str(rt["id"])
            card = self._runtimeCards.get(rid)
            if card is None:
                card = _RemoteRuntimeCard(
                    rt,
                    onInstall=self._onInstallRuntime,
                    onCancel=self._onCancelRuntime,
                    onUninstall=self._onUninstallRuntime,
                    parent=self.runtimesGroup,
                )
                self._runtimeCards[rid] = card
                self.runtimesGroup.addSettingCard(card)
            else:
                card.updateState(rt)

        total = len(valid)
        installed = sum(1 for r in valid if r.get("isInstalled"))
        pending = total - installed
        updatable = sum(1 for r in valid if r.get("isInstalled") and r.get("hasUpdate"))
        if total == 0:
            summary = self.tr("暂无可管理的运行时")
        else:
            summary = self.tr("共 {0} 项，已安装 {1}，未安装 {2}").format(total, installed, pending)
            if updatable > 0:
                summary += self.tr("，{0} 项可更新").format(updatable)
        self.runtimesSummaryCard.setContent(summary)

        if (
            self._client.isConnected
            and not self._didAutoRefreshRuntimes
            and any(
                r.get("isInstalled")
                and not r.get("isBusy")
                and not str(r.get("version") or "").strip()
                for r in valid
            )
        ):
            self._didAutoRefreshRuntimes = True
            self._client.runAsync(self._client.refreshRuntimes(), owner=self)

    def _onInstallRuntime(self, runtimeId: str) -> None:
        if not self._client.isConnected or not runtimeId:
            return
        self._client.runAsync(
            self._client.installRuntime(runtimeId),
            failed=lambda err: InfoBar.error(
                self.tr("安装组件失败"),
                str(err),
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            ),
            owner=self,
        )

    def _onCancelRuntime(self, runtimeId: str) -> None:
        if not self._client.isConnected or not runtimeId:
            return
        self._client.runAsync(self._client.cancelRuntimeInstall(runtimeId), owner=self)

    def _onUninstallRuntime(self, runtimeId: str) -> None:
        if not self._client.isConnected or not runtimeId:
            return
        self._client.runAsync(
            self._client.uninstallRuntime(runtimeId),
            done=lambda ok: InfoBar.success(
                self.tr("已卸载 NAS 组件") if ok else self.tr("无法卸载系统自带组件"),
                runtimeId,
                duration=3000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            ),
            failed=lambda err: InfoBar.error(
                self.tr("卸载组件失败"),
                str(err),
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            ),
            owner=self,
        )

    # ── Independent NAS settings (directly in vBoxLayout for SettingGroupNav & search) ──

    def _commitRemoteSetting(self, key: str, value: Any) -> None:
        if not self._client.isConnected or self._isSyncPcSettingsEnabled():
            return
        self._client.runAsync(
            self._client.setRemoteSetting(key, value),
            failed=lambda err: InfoBar.error(
                self.tr("保存 NAS 设置失败"),
                f"{key}: {err}",
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            ),
            owner=self,
        )

    def _renderRemoteSettings(self, settings: dict[str, Any]) -> None:
        if not isinstance(settings, dict) or not settings:
            return
        if "preBlockNum" in settings:
            with QSignalBlocker(self.remotePreBlockSpin):
                self.remotePreBlockSpin.setValue(max(1, min(256, int(settings["preBlockNum"] or 8))))
        if "maxTaskNum" in settings:
            with QSignalBlocker(self.remoteMaxTaskSpin):
                self.remoteMaxTaskSpin.setValue(max(1, min(64, int(settings["maxTaskNum"] or 3))))
        if "isSpeedLimitEnabled" in settings:
            with QSignalBlocker(self.remoteSpeedLimitSwitch):
                self.remoteSpeedLimitSwitch.setChecked(bool(settings["isSpeedLimitEnabled"]))
        if "speedLimitation" in settings:
            kb = max(0, int(int(settings["speedLimitation"] or 0) // 1024))
            with QSignalBlocker(self.remoteSpeedLimitSpin):
                self.remoteSpeedLimitSpin.setValue(kb)
        if "autoSpeedUp" in settings:
            with QSignalBlocker(self.remoteAutoSpeedUpSwitch):
                self.remoteAutoSpeedUpSwitch.setChecked(bool(settings["autoSpeedUp"]))
        if "shouldVerifySsl" in settings:
            with QSignalBlocker(self.remoteVerifySslSwitch):
                self.remoteVerifySslSwitch.setChecked(bool(settings["shouldVerifySsl"]))
        if "proxyServer" in settings:
            with QSignalBlocker(self.remoteProxyEdit):
                self.remoteProxyEdit.setText(str(settings["proxyServer"] or "Off"))

    def _loadRemotePackUis(self) -> None:
        if not self._client.isConnected or self._packUisLoaded:
            return
        self._packUisLoaded = True
        self._client.runAsync(
            self._client.fetchPackUis(),
            done=self._buildRemotePackGroups,
            failed=lambda _: setattr(self, "_packUisLoaded", False),
            owner=self,
        )

    def _buildRemotePackGroups(self, packUis: Any) -> None:
        for group in self._remotePackGroups:
            self.vBoxLayout.removeWidget(group)
            group.deleteLater()
        self._remotePackGroups.clear()
        self._remotePackWidgets.clear()

        if not isinstance(packUis, dict):
            self.groupNav.refresh()
            return

        currentValues = getattr(self._client, "remotePackSettings", {}) or {}
        showIndependent = bool(self._client.isConnected) and not self._isSyncPcSettingsEnabled()

        for packId, info in packUis.items():
            if packId == "fnos_pack" or not isinstance(info, dict):
                continue
            rawFields = info.get("fields") or []
            fields = [f for f in rawFields if isinstance(f, dict) and f.get("key") and not _isExcludedPackField(f)]
            if not fields:
                continue

            packTitle = _friendlyPackTitle(packId, str(info.get("name") or ""))
            group = CollapsibleSettingCardGroup(
                self.tr("NAS {0}").format(packTitle),
                f"fnos_remote_pack_{packId}",
                self.container,
            )
            group._setCollapsed(False, animate=False)
            packVals = currentValues.get(packId, {}) if isinstance(currentValues, dict) else {}

            for field in fields:
                key = str(field["key"])
                ftype = str(field.get("type") or "str").lower()
                val = packVals.get(key, field.get("value", field.get("default")))
                card = SettingCard(FluentIcon.SETTING, _friendlyFieldTitle(key), "", group)
                widget: QWidget

                if ftype == "bool":
                    sw = SwitchButton(card)
                    sw.setChecked(bool(val))
                    sw.checkedChanged.connect(
                        lambda c, p=packId, k=key: self._commitRemotePackSetting(p, k, bool(c))
                    )
                    widget = sw
                elif ftype == "options":
                    cb = ComboBox(card)
                    cb.setMinimumWidth(180)
                    options = field.get("options") or []
                    for opt in options:
                        cb.addItem(str(opt), userData=opt)
                    idx = cb.findData(val)
                    if idx < 0:
                        idx = cb.findText(str(val))
                    if idx >= 0:
                        cb.setCurrentIndex(idx)
                    cb.currentIndexChanged.connect(
                        lambda i, box=cb, p=packId, k=key: self._commitRemotePackSetting(p, k, box.itemData(i))
                    )
                    widget = cb
                elif ftype == "range":
                    sp = SpinBox(card)
                    sp.setMinimumWidth(140)
                    lo = int(field.get("min") if field.get("min") is not None else 0)
                    hi = int(field.get("max") if field.get("max") is not None else 100000)
                    sp.setRange(lo, hi)
                    try:
                        sp.setValue(int(val or lo))
                    except (TypeError, ValueError):
                        sp.setValue(lo)
                    sp.valueChanged.connect(
                        lambda v, p=packId, k=key: self._commitRemotePackSetting(p, k, int(v))
                    )
                    widget = sp
                else:
                    le = LineEdit(card)
                    le.setMinimumWidth(200)
                    le.setClearButtonEnabled(True)
                    le.setText("" if val is None else str(val))
                    le.editingFinished.connect(
                        lambda edit=le, p=packId, k=key: self._commitRemotePackSetting(p, k, edit.text().strip())
                    )
                    widget = le

                addCardWidget(card, widget)
                group.addSettingCard(card)
                self._remotePackWidgets[(packId, key)] = (ftype, widget)

            group.setVisible(showIndependent)
            self.addSettingGroup(group)
            self._remotePackGroups.append(group)

        self.groupNav.refresh()

    def _renderRemotePackSettings(self, packSettings: dict[str, Any]) -> None:
        if not isinstance(packSettings, dict):
            return
        for (packId, key), (ftype, widget) in self._remotePackWidgets.items():
            packVals = packSettings.get(packId)
            if not isinstance(packVals, dict) or key not in packVals:
                continue
            val = packVals[key]
            with QSignalBlocker(widget):
                if ftype == "bool" and isinstance(widget, SwitchButton):
                    widget.setChecked(bool(val))
                elif ftype == "options" and isinstance(widget, ComboBox):
                    idx = widget.findData(val)
                    if idx < 0:
                        idx = widget.findText(str(val))
                    if idx >= 0:
                        widget.setCurrentIndex(idx)
                elif ftype == "range" and isinstance(widget, SpinBox):
                    try:
                        widget.setValue(int(val))
                    except (TypeError, ValueError):
                        pass
                elif isinstance(widget, LineEdit):
                    widget.setText("" if val is None else str(val))

    def _commitRemotePackSetting(self, packId: str, key: str, value: Any) -> None:
        if not self._client.isConnected or self._isSyncPcSettingsEnabled():
            return
        self._client.runAsync(
            self._client.setRemotePackSetting(packId, key, value),
            failed=lambda err: InfoBar.error(
                self.tr("保存 NAS 功能包设置失败"),
                f"{packId}.{key}: {err}",
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            ),
            owner=self,
        )

    # ── Pack self-update card ──

    def _disconnectUpdater(self, updater: Any) -> None:
        try:
            updater.changed.disconnect(self._onPackUpdateChanged)
        except (RuntimeError, TypeError):
            pass

    def _refreshPackUpdateCard(self) -> None:
        updater = getattr(self._pack, "updater", None)
        if updater is None:
            self.updateGroup.hide()
            return
        self._onPackUpdateChanged(updater.info)

    def _onPackUpdateChanged(self, info: Any) -> None:
        stateName = getattr(getattr(info, "state", None), "name", "IDLE")
        curVer = str(getattr(info, "currentVersion", "") or "")
        latestVer = str(getattr(info, "latestVersion", "") or "")
        progress = float(getattr(info, "progress", 0.0) or 0.0)
        error = str(getattr(info, "error", "") or "").strip()
        releaseUrl = str(getattr(info, "releaseUrl", "") or "").strip()

        self.releaseNotesBtn.setVisible(bool(releaseUrl))

        if stateName == "CHECKING":
            self.updateCard.setContent(self.tr("正在检查更新..."))
            self.updateActionBtn.setText(self.tr("检查中..."))
            self.updateActionBtn.setEnabled(False)
        elif stateName == "AVAILABLE":
            self.updateCard.setContent(
                self.tr("当前版本: v{0}，最新版本: v{1}").format(curVer, latestVer)
            )
            self.updateActionBtn.setText(self.tr("立即更新"))
            self.updateActionBtn.setEnabled(True)
        elif stateName == "DOWNLOADING":
            self.updateCard.setContent(
                self.tr("正在下载更新 v{0} ({1}%)").format(latestVer, int(progress))
            )
            self.updateActionBtn.setText(self.tr("下载中..."))
            self.updateActionBtn.setEnabled(False)
        elif stateName == "READY":
            self.updateCard.setContent(
                self.tr("更新 v{0} 已就绪，重启软件后生效").format(latestVer or curVer)
            )
            self.updateActionBtn.setText(self.tr("重启生效"))
            self.updateActionBtn.setEnabled(True)
        elif stateName == "FAILED":
            self.updateCard.setContent(
                self.tr("更新失败: {0}").format(error) if error else self.tr("检查或下载更新失败")
            )
            self.updateActionBtn.setText(self.tr("重试"))
            self.updateActionBtn.setEnabled(True)
        else:
            if curVer:
                self.updateCard.setContent(self.tr("当前版本: v{0}").format(curVer))
            else:
                self.updateCard.setContent(self.tr("检查 NAS 功能包新版本"))
            self.updateActionBtn.setText(self.tr("检查更新"))
            self.updateActionBtn.setEnabled(True)

    def _onUpdateActionClicked(self) -> None:
        updater = getattr(self._pack, "updater", None)
        if updater is None:
            return
        stateName = getattr(getattr(updater.info, "state", None), "name", "IDLE")
        if stateName == "AVAILABLE":
            updater.download()
        elif stateName == "READY":
            QCoreApplication.quit()
        elif stateName == "FAILED" and getattr(updater.info, "downloadUrl", ""):
            updater.download()
        else:
            updater.check()

    def _onReleaseNotesClicked(self) -> None:
        updater = getattr(self._pack, "updater", None)
        if updater is None:
            return
        url = str(getattr(updater.info, "releaseUrl", "") or "").strip()
        if url:
            QDesktopServices.openUrl(QUrl(url))
