from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QSignalBlocker, QSize, Qt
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
    SwitchSettingCard,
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
        self.spinner = IndeterminateProgressRing(self)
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

        self.spinner.setFixedSize(20, 20)
        self.spinner.setStrokeWidth(2)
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
        self.spinner.setVisible(loading)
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
        suffix = f"  ·  剩余 {toReadableSize(freeBytes)}" if isinstance(freeBytes, (int, float)) and freeBytes > 0 else ""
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
            return f"{name} · {title}"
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
                verPart = f"{verPart} · {self.tr('系统自带')}"
            self.setContent(verPart)
        else:
            self.setContent(
                self.tr("未安装（待安装）") + (f" · {desc}" if desc else "")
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
        self._client = pack.client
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
        self._initLayout()
        self._bind()

        self._syncFromConfig()
        self._refreshConnectionBanner(self._client.isConnected, self._client.statusText)
        self.groupNav.refresh()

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
            self.tr("连接与配对"), "fnos_connection", self.container
        )
        self.connectionGroup._setCollapsed(False, animate=False)

        # Status & Connect / Pair card (native PrimaryPushSettingCard inside group)
        self.statusCard = PrimaryPushSettingCard(
            self.tr("立即连接"),
            FluentIcon.CLOUD,
            self.tr("未连接到飞牛 NAS"),
            self.tr("配置 NAS 地址并完成配对后即可同步与远程下载"),
            self.connectionGroup,
        )
        self.connectButton = self.statusCard.button
        self.pairButton = PushButton(FluentIcon.FINGERPRINT, self.tr("一键配对"), self.statusCard)
        addCardWidget(self.statusCard, self.pairButton, before=self.statusCard.button, spacing=8)

        # LAN scan card
        self.scanCard = PushSettingCard(
            self.tr("扫描局域网"),
            FluentIcon.SEARCH,
            self.tr("发现局域网中的飞牛 NAS"),
            self.tr("自动扫描当前局域网内开启 PC 互联的 Ghost Downloader 服务端"),
            self.connectionGroup,
        )
        self.scanSpinner = IndeterminateProgressRing(self.scanCard)
        self.scanSpinner.setFixedSize(20, 20)
        self.scanSpinner.setStrokeWidth(2)
        self.scanSpinner.hide()
        addCardWidget(self.scanCard, self.scanSpinner, before=self.scanCard.button, spacing=8)

        # Host
        self.hostCard = SettingCard(
            FluentIcon.GLOBE,
            self.tr("NAS 地址"),
            self.tr("局域网 IP 或主机名（例如 192.168.1.100）"),
            self.connectionGroup,
        )
        self.hostEdit = LineEdit(self.hostCard)
        self.hostEdit.setMinimumWidth(220)
        self.hostEdit.setClearButtonEnabled(True)
        self.hostEdit.setPlaceholderText("192.168.1.100")
        addCardWidget(self.hostCard, self.hostEdit)

        # Port
        self.portCard = SettingCard(
            FluentIcon.COMMAND_PROMPT,
            self.tr("互联端口"),
            self.tr("飞牛 NAS Peer Link 服务端口，默认 14371"),
            self.connectionGroup,
        )
        self.portSpin = SpinBox(self.portCard)
        self.portSpin.setRange(1, 65535)
        self.portSpin.setMinimumWidth(160)
        addCardWidget(self.portCard, self.portSpin)

        # Token
        self.tokenCard = SettingCard(
            FluentIcon.FINGERPRINT,
            self.tr("配对 Token"),
            self.tr("可在飞牛 WebUI 设置页复制，或点击上方「一键配对」自动获取"),
            self.connectionGroup,
        )
        self.tokenEdit = PasswordLineEdit(self.tokenCard)
        self.tokenEdit.setMinimumWidth(240)
        self.tokenEdit.setClearButtonEnabled(True)
        self.tokenEdit.setPlaceholderText(self.tr("输入或自动配对获取 Token"))
        addCardWidget(self.tokenCard, self.tokenEdit)

        # Auto connect
        self.autoConnectCard = SwitchSettingCard(
            FluentIcon.SYNC,
            self.tr("启动时自动连接 NAS"),
            self.tr("桌面端启动后自动连接已配置的飞牛 NAS 并同步下载任务"),
            self._config.autoConnect,
            self.connectionGroup,
        )

        # Default target (PC / NAS)
        self.defaultTargetCard = SettingCard(
            FluentIcon.DOWNLOAD,
            self.tr("默认下载目标"),
            self.tr("打开新建任务窗口时的默认下载位置"),
            self.connectionGroup,
        )
        self.targetCombo = ComboBox(self.defaultTargetCard)
        self.targetCombo.setMinimumWidth(160)
        self.targetCombo.addItem(self.tr("PC 本地"), userData="pc")
        self.targetCombo.addItem(self.tr("飞牛 NAS"), userData="nas")
        addCardWidget(self.defaultTargetCard, self.targetCombo)

        self.connectionGroup.addSettingCards([
            self.statusCard,
            self.scanCard,
            self.hostCard,
            self.portCard,
            self.tokenCard,
            self.autoConnectCard,
            self.defaultTargetCard,
        ])
        self.addSettingGroup(self.connectionGroup)

    def _initSyncGroup(self) -> None:
        self.syncGroup = CollapsibleSettingCardGroup(
            self.tr("下载目录与同步"), "fnos_sync", self.container
        )
        self.syncGroup._setCollapsed(False, animate=False)

        self.defaultFolderCard = SettingCard(
            FluentIcon.FOLDER,
            self.tr("NAS 默认保存目录"),
            self.tr("未设置（将使用 NAS 默认共享目录）"),
            self.syncGroup,
        )
        self.browseFolderBtn = PushButton(FluentIcon.FOLDER, self.tr("浏览目录"), self.defaultFolderCard)
        self.refreshRootsBtn = ToolButton(FluentIcon.SYNC, self.defaultFolderCard)
        self.refreshRootsBtn.setToolTip(self.tr("刷新 NAS 根目录"))
        self.refreshRootsBtn.installEventFilter(ToolTipFilter(self.refreshRootsBtn))
        addCardWidget(self.defaultFolderCard, self.browseFolderBtn, spacing=8)
        addCardWidget(self.defaultFolderCard, self.refreshRootsBtn, spacing=8)

        self.syncPcSettingsCard = SwitchSettingCard(
            FluentIcon.SYNC,
            self.tr("同步 PC 设置到 NAS"),
            self.tr("自动同步下载线程、限速与视频画质/音轨/弹幕/字幕等功能包选项，不同步下载目录与代理"),
            self._config.syncPcSettings,
            self.syncGroup,
        )

        self.syncActionCard = PrimaryPushSettingCard(
            self.tr("立即同步"),
            FluentIcon.UPDATE,
            self.tr("立即同步 PC 设置"),
            self.tr("连接 NAS 后将自动同步 PC 端设置"),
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
            self.tr("NAS 运行组件"), "fnos_runtimes", self.container
        )
        self.runtimesGroup._setCollapsed(False, animate=False)

        self.runtimesSummaryCard = SettingCard(
            FluentIcon.APPLICATION,
            self.tr("运行组件状态"),
            self.tr("正在获取飞牛 NAS 运行组件状态..."),
            self.runtimesGroup,
        )
        self.refreshRuntimesBtn = ToolButton(FluentIcon.SYNC, self.runtimesSummaryCard)
        self.refreshRuntimesBtn.setToolTip(self.tr("刷新组件状态"))
        self.refreshRuntimesBtn.installEventFilter(ToolTipFilter(self.refreshRuntimesBtn))
        addCardWidget(self.runtimesSummaryCard, self.refreshRuntimesBtn)

        self.runtimesGroup.addSettingCard(self.runtimesSummaryCard)
        self.runtimesGroup.hide()
        self.addSettingGroup(self.runtimesGroup)

    def _initRemoteGeneralGroup(self) -> None:
        self.remoteGeneralGroup = CollapsibleSettingCardGroup(
            self.tr("NAS 独立通用设置"), "fnos_remote_general", self.container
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

    def _initLayout(self) -> None:
        self.hBoxLayout.setContentsMargins(0, 0, 0, 0)
        self.hBoxLayout.setSpacing(0)
        self.hBoxLayout.addWidget(self.groupNav)
        self.hBoxLayout.addWidget(self.scrollArea, 1)

    def _bind(self) -> None:
        self.statusCard.clicked.connect(self._onConnectClicked)
        self.pairButton.clicked.connect(self._onPairClicked)
        self.scanCard.clicked.connect(self._onScanClicked)

        self.hostEdit.editingFinished.connect(self._saveHost)
        self.portSpin.valueChanged.connect(self._savePort)
        self.tokenEdit.editingFinished.connect(self._saveToken)
        self.targetCombo.currentIndexChanged.connect(self._saveDefaultTarget)

        self.browseFolderBtn.clicked.connect(self._onBrowseFolderClicked)
        self.refreshRootsBtn.clicked.connect(self._onRefreshRootsClicked)

        self.syncActionCard.clicked.connect(self._onSyncNowClicked)
        self._config.syncPcSettings.valueChanged.connect(self._onSyncModeChanged)
        self.refreshRuntimesBtn.clicked.connect(self._onRefreshRuntimesClicked)

        self.remotePreBlockSpin.valueChanged.connect(lambda v: self._commitRemoteSetting("preBlockNum", int(v)))
        self.remoteMaxTaskSpin.valueChanged.connect(lambda v: self._commitRemoteSetting("maxTaskNum", int(v)))
        self.remoteSpeedLimitSwitch.checkedChanged.connect(lambda c: self._commitRemoteSetting("isSpeedLimitEnabled", bool(c)))
        self.remoteSpeedLimitSpin.valueChanged.connect(lambda v: self._commitRemoteSetting("speedLimitation", int(v) * 1024))
        self.remoteAutoSpeedUpSwitch.checkedChanged.connect(lambda c: self._commitRemoteSetting("autoSpeedUp", bool(c)))
        self.remoteVerifySslSwitch.checkedChanged.connect(lambda c: self._commitRemoteSetting("shouldVerifySsl", bool(c)))
        self.remoteProxyEdit.editingFinished.connect(
            lambda: self._commitRemoteSetting("proxyServer", self.remoteProxyEdit.text().strip() or "Off")
        )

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
        syncOn = bool(self._config.syncPcSettings.value)
        groups: set[CollapsibleSettingCardGroup] = {self.connectionGroup, self.syncGroup}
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

    # ── Config sync & connection banner ──

    def _syncFromConfig(self) -> None:
        self.hostEdit.setText(str(self._config.host.value or ""))
        self.portSpin.blockSignals(True)
        self.portSpin.setValue(int(self._config.port.value or 14371))
        self.portSpin.blockSignals(False)
        self.tokenEdit.setText(str(self._config.token.value or ""))

        target = str(self._config.defaultTarget.value or "pc")
        self.targetCombo.blockSignals(True)
        idx = self.targetCombo.findData(target)
        self.targetCombo.setCurrentIndex(idx if idx >= 0 else 0)
        self.targetCombo.blockSignals(False)

        self._refreshFolderLabel()

    def _saveHost(self) -> None:
        cfg.set(self._config.host, self.hostEdit.text().strip())

    def _savePort(self, value: int) -> None:
        cfg.set(self._config.port, int(value))

    def _saveToken(self) -> None:
        cfg.set(self._config.token, self.tokenEdit.text().strip())

    def _saveDefaultTarget(self, index: int) -> None:
        data = self.targetCombo.itemData(index)
        if data in ("pc", "nas"):
            cfg.set(self._config.defaultTarget, data)

    def _refreshFolderLabel(self) -> None:
        folder = str(self._config.lastNasFolder.value or "").strip() or getattr(self._client, "defaultRoot", "")
        self.defaultFolderCard.setContent(folder or self.tr("未设置（将使用 NAS 默认共享目录）"))

    def _refreshConnectionBanner(self, connected: bool, statusText: str) -> None:
        isConnecting = bool(getattr(self._client, "isConnecting", False))
        isReconnecting = bool(getattr(self._client, "isReconnecting", False))
        if connected:
            name = (
                getattr(self._client, "hostname", "")
                or str(self._config.hostname.value or "")
                or str(self._config.host.value or "飞牛 NAS")
            )
            host = str(self._config.host.value or "")
            port = int(self._config.port.value or 14371)
            self.statusCard.setTitle(self.tr("已连接到 {0}").format(name))
            self.statusCard.setContent(f"{host}:{port}" + (f" · {statusText}" if statusText else ""))
            self.connectButton.setText(self.tr("断开连接"))
        elif isConnecting:
            host = str(self._config.host.value or "")
            port = int(self._config.port.value or 14371)
            self.statusCard.setTitle(self.tr("正在连接飞牛 NAS..."))
            self.statusCard.setContent(statusText or f"{host}:{port}")
            self.connectButton.setText(self.tr("停止连接"))
        elif isReconnecting:
            self.statusCard.setTitle(self.tr("连接失败，等待重连"))
            self.statusCard.setContent(statusText or self.tr("正在等待自动重试"))
            self.connectButton.setText(self.tr("立即重试"))
        else:
            self.statusCard.setTitle(self.tr("未连接到飞牛 NAS"))
            self.statusCard.setContent(statusText or self.tr("配置 NAS 地址并完成配对后即可同步与远程下载"))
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
            if not self._config.syncPcSettings.value:
                self._loadRemotePackUis()
        else:
            self._packUisLoaded = False
            self._didAutoRefreshRuntimes = False

    def _onConnectClicked(self) -> None:
        if self._client.isConnected or bool(getattr(self._client, "isConnecting", False)):
            self._client.runAsync(self._client.disconnect(), owner=self)
            return
        self._saveHost()
        self._savePort(self.portSpin.value())
        self._saveToken()
        if not str(self._config.host.value or "").strip():
            InfoBar.warning(
                self.tr("请先填写 NAS 地址"),
                self.tr("可手动输入 IP 或点击“扫描局域网”自动发现"),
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
        self._saveHost()
        self._savePort(self.portSpin.value())
        host = str(self._config.host.value or "").strip()
        port = int(self._config.port.value or 14371)
        if not host:
            InfoBar.warning(
                self.tr("请先填写 NAS 地址"),
                self.tr("请先扫描或输入飞牛 NAS 的局域网 IP"),
                duration=3000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )
            return

        self.pairButton.setEnabled(False)
        self.pairButton.setText(self.tr("等待 NAS 批准..."))
        InfoBar.info(
            self.tr("已发送配对请求"),
            self.tr("请在飞牛 NAS WebUI 弹出的审批对话框中点击“批准连接”"),
            duration=8000,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=self.window(),
        )
        self._client.runAsync(
            self._client.requestPair(host, port),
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
                self.tr("已自动保存 Token 并连接到 {0}").format(result.get("hostname") or self._config.host.value),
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
        self.scanCard.button.setEnabled(False)
        self.scanSpinner.show()
        self._client.runAsync(
            self._client.discoverLan(timeout=1.5),
            done=self._onScanFinished,
            failed=self._onScanFailed,
            owner=self,
        )

    def _onScanFinished(self, devices: list[dict[str, Any]]) -> None:
        self.scanCard.button.setEnabled(True)
        self.scanSpinner.hide()
        self._clearDeviceCards()

        if not devices:
            InfoBar.warning(
                self.tr("未发现飞牛 NAS"),
                self.tr("请确认飞牛端已开启「PC 桌面端互联」且处于同一局域网"),
                duration=4000,
                position=InfoBarPosition.BOTTOM_RIGHT,
                parent=self.window(),
            )
            return

        insertPos = self.connectionGroup.cardLayout.indexOf(self.scanCard) + 1
        for device in devices:
            hostname = str(device.get("hostname") or device.get("host") or "fnOS NAS")
            host = str(device.get("host") or device.get("ip") or "")
            port = int(device.get("port") or 14371)
            version = str(device.get("version") or "")
            subtitle = f"{host}:{port}" + (f" · v{version}" if version else "")

            card = PushSettingCard(
                self.tr("使用此设备"),
                FluentIcon.CLOUD,
                self.tr("发现设备: {0}").format(hostname),
                subtitle,
                self.connectionGroup,
            )
            card.clicked.connect(lambda _=False, d=device: self._onDeviceSelected(d))
            self.connectionGroup.addSettingCard(card)
            # Re-position right below scanCard inside the same group
            self.connectionGroup.cardLayout.removeWidget(card)
            self.connectionGroup.cardLayout.insertWidget(insertPos, card)
            insertPos += 1
            self._deviceCards.append(card)

    def _onScanFailed(self, error: Exception) -> None:
        self.scanCard.button.setEnabled(True)
        self.scanSpinner.hide()
        InfoBar.error(
            self.tr("扫描失败"),
            str(error),
            duration=4000,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=self.window(),
        )

    def _onDeviceSelected(self, device: dict[str, Any]) -> None:
        host = str(device.get("host") or device.get("ip") or "").strip()
        port = int(device.get("port") or 14371)
        hostname = str(device.get("hostname") or "").strip()
        if host:
            self.hostEdit.setText(host)
            cfg.set(self._config.host, host)
        self.portSpin.setValue(port)
        cfg.set(self._config.port, port)
        if hostname:
            cfg.set(self._config.hostname, hostname)
        self._clearDeviceCards()
        InfoBar.success(
            self.tr("已填入 NAS 地址"),
            self.tr("{0}:{1}，请点击「一键配对」或「立即连接」").format(host, port),
            duration=3500,
            position=InfoBarPosition.BOTTOM_RIGHT,
            parent=self.window(),
        )

    def _onBrowseFolderClicked(self) -> None:
        if not self._client.isConnected:
            return
        initial = str(self._config.lastNasFolder.value or "").strip() or getattr(self._client, "defaultRoot", "")
        dialog = NasFolderDialog(self._client, self._runner, initialPath=initial, parent=self.window())
        if dialog.exec():
            chosen = dialog.selectedPath().strip()
            if chosen:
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
        syncOn = bool(self._config.syncPcSettings.value)
        self.syncActionCard.setVisible(syncOn)
        self.runtimesGroup.setVisible(connected)
        showIndependent = connected and not syncOn
        self.remoteGeneralGroup.setVisible(showIndependent)
        for group in self._remotePackGroups:
            group.setVisible(showIndependent)
        self.groupNav.refresh()

    def _onSyncModeChanged(self, enabled: bool) -> None:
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
            summary = self.tr("暂无可管理的运行组件")
        else:
            summary = self.tr("共 {0} 个组件 · 已安装 {1}，待安装 {2}").format(total, installed, pending)
            if updatable > 0:
                summary += self.tr(" · {0} 个可更新").format(updatable)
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
        if not self._client.isConnected or self._config.syncPcSettings.value:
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
        showIndependent = bool(self._client.isConnected) and not bool(self._config.syncPcSettings.value)

        for packId, info in packUis.items():
            if packId == "fnos_pack" or not isinstance(info, dict):
                continue
            rawFields = info.get("fields") or []
            fields = [f for f in rawFields if isinstance(f, dict) and f.get("key") and not _isExcludedPackField(f)]
            if not fields:
                continue

            packTitle = _friendlyPackTitle(packId, str(info.get("name") or ""))
            group = CollapsibleSettingCardGroup(
                self.tr("NAS · {0}").format(packTitle),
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
        if not self._client.isConnected or self._config.syncPcSettings.value:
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
