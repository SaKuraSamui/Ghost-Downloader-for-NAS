from __future__ import annotations

from bisect import bisect_right
import json
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QEvent, QFileInfo, QObject, QPoint, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QFileIconProvider,
    QHBoxLayout,
    QListWidgetItem,
    QSizePolicy,
    QWidget,
)
from qfluentwidgets import (
    Action,
    BodyLabel,
    CaptionLabel,
    CheckableMenu,
    ComboBox,
    FluentIcon,
    IconWidget,
    ImageLabel,
    LineEdit,
    ListWidget,
    MenuIndicatorType,
    MessageBoxBase,
    PrimaryPushButton,
    PushButton,
    RoundMenu,
    SegmentedWidget,
    SubtitleLabel,
    ToolTipFilter,
    TransparentToolButton,
    isDarkTheme,
)

from app.config.cfg import cfg
from app.format import toReadableSize
from app.i18n import toLocalizedError
from app.view.cards.draft_cards import FailedDraftCard
from app.view.components.labels import EditableLabel, ElidedLabel
from app.view.components.range_slider import RangeSlider
from app.view.components.track_bar import MenuTrackButton, TrackButton

from .setting_page import NasFolderDialog, populateServerCombo, showInfoBar
from .task import _parseError

if TYPE_CHECKING:
    from app.view.dialogs.task_draft import TaskDraftDialog

MENU_ROW_HEIGHT = 36

_FILE_ICON_PROVIDER: QFileIconProvider | None = None
_FILE_ICON_CACHE: dict[str, QPixmap] = {}


def _fileExtKey(name: str) -> str:
    dot = name.rfind(".")
    if dot >= 0 and "/" not in name[dot:] and "\\" not in name[dot:]:
        return name[dot:].lower()
    return ""


def _fileIconPixmap(name: str) -> QPixmap:
    """Return cached 16x16 OS file icon pixmap keyed by file extension."""
    global _FILE_ICON_PROVIDER
    ext = _fileExtKey(name)
    cached = _FILE_ICON_CACHE.get(ext)
    if cached is not None:
        return cached
    if _FILE_ICON_PROVIDER is None:
        _FILE_ICON_PROVIDER = QFileIconProvider()
    pix = _FILE_ICON_PROVIDER.icon(QFileInfo(f"file{ext}" if ext else "file")).pixmap(16, 16)
    if len(_FILE_ICON_CACHE) >= 128:
        _FILE_ICON_CACHE.pop(next(iter(_FILE_ICON_CACHE)))
    _FILE_ICON_CACHE[ext] = pix
    return pix


def _formatRemoteError(error: Any) -> str:
    """Format a remote TaskError dict/object with params interpolation and safe fallback."""
    if error is None:
        return ""
    parsed = _parseError(error)
    text = ""
    if parsed is not None:
        try:
            text = toLocalizedError(parsed)
        except Exception:
            text = parsed.message
            if parsed.params:
                for k, v in parsed.params.items():
                    text = text.replace(f"{{{k}}}", str(v))
    elif not isinstance(error, dict):
        text = str(error)

    text = text.replace("：{detail}", "").replace(": {detail}", "").replace("{detail}", "").strip()
    return text or "解析失败"


def _formatOptionLabel(option: dict[str, Any]) -> str:
    label = str(option.get("label") or option.get("key") or "")
    params = option.get("params")
    if isinstance(params, dict):
        for k, v in params.items():
            label = label.replace(f"{{{k}}}", str(v))
    return label


def _controlSelectedValues(control: dict[str, Any]) -> list[str]:
    values = control.get("values")
    if isinstance(values, list):
        return [str(v) for v in values if str(v).strip()]
    raw = str(control.get("value") or "").strip()
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _controlIcon(controlId: str) -> FluentIcon:
    if controlId == "video":
        return FluentIcon.VIDEO
    if controlId in {"audio", "language"}:
        return FluentIcon.HEADPHONE
    if controlId == "cover":
        return FluentIcon.PHOTO
    if controlId == "danmaku":
        return FluentIcon.CHAT
    if controlId == "subtitles":
        return FluentIcon.LANGUAGE
    return FluentIcon.SETTING


def toTrimTimeText(seconds: int) -> str:
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parseTimeInput(text: str) -> int:
    text = text.strip()
    if not text:
        return 0
    parts = text.split(":")
    try:
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        return int(text)
    except ValueError:
        return 0


class _NasFileSelectDialog(MessageBoxBase):
    """Multi-file / episode selection dialog for remote NAS drafts."""

    def __init__(self, files: list[dict[str, Any]], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._files = [f for f in files if isinstance(f, dict)]

        self.titleLabel = SubtitleLabel(self.tr("选择文件 / 分P"), self)
        self.listWidget = ListWidget(self)
        self.selectAllBtn = PrimaryPushButton(self.tr("全选"), self)
        self.clearBtn = PushButton(self.tr("全不选"), self)
        self.invertBtn = PushButton(self.tr("反选"), self)
        self.summaryLabel = BodyLabel("", self)

        self.widget.setMinimumWidth(540)
        self.yesButton.setText(self.tr("确定"))
        self.cancelButton.setText(self.tr("取消"))
        self.listWidget.setMinimumHeight(260)

        for idx, f in enumerate(self._files):
            fileIdx = int(f.get("index", idx))
            path = str(f.get("path") or f"#{fileIdx + 1}")
            size = int(f.get("size") or 0)
            label = f"{path}  ({toReadableSize(size)})" if size > 0 else path
            item = QListWidgetItem(label)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if f.get("isSelected", True) else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, fileIdx)
            item.setSizeHint(QSize(0, 32))
            self.listWidget.addItem(item)

        actionsRow = QHBoxLayout()
        actionsRow.setSpacing(8)
        actionsRow.addWidget(self.selectAllBtn)
        actionsRow.addWidget(self.clearBtn)
        actionsRow.addWidget(self.invertBtn)
        actionsRow.addStretch(1)
        actionsRow.addWidget(self.summaryLabel)

        self.viewLayout.addWidget(self.titleLabel)
        self.viewLayout.addWidget(self.listWidget)
        self.viewLayout.addLayout(actionsRow)

        self.selectAllBtn.clicked.connect(lambda: self._setAll(True))
        self.clearBtn.clicked.connect(lambda: self._setAll(False))
        self.invertBtn.clicked.connect(self._invert)
        self.listWidget.itemChanged.connect(lambda _: self._refreshSummary())
        self._refreshSummary()

    def _setAll(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        for i in range(self.listWidget.count()):
            self.listWidget.item(i).setCheckState(state)
        self._refreshSummary()

    def _invert(self) -> None:
        for i in range(self.listWidget.count()):
            it = self.listWidget.item(i)
            it.setCheckState(
                Qt.CheckState.Unchecked if it.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked
            )
        self._refreshSummary()

    def _refreshSummary(self) -> None:
        sel = len(self.selectedIndexes())
        self.summaryLabel.setText(self.tr("已选 {0}/{1}").format(sel, self.listWidget.count()))
        self.yesButton.setEnabled(sel > 0)

    def selectedIndexes(self) -> list[int]:
        result: list[int] = []
        for i in range(self.listWidget.count()):
            it = self.listWidget.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                result.append(int(it.data(Qt.ItemDataRole.UserRole)))
        return result


class _MultiSelectTrackButton(TrackButton):
    """Compact 28x28 TrackButton opening a multi-select CheckableMenu."""

    selectionPicked = Signal(str)

    def setMultiOptions(
        self,
        options: list[tuple[str, str]],
        selected: set[str],
        *,
        isOptional: bool = True,
    ) -> None:
        self._options = list(options)
        self._selected = set(selected)
        self._isOptional = isOptional
        self.setChecked(bool(self._selected))

    def _postInit(self) -> None:
        super()._postInit()
        self._options: list[tuple[str, str]] = []
        self._selected: set[str] = set()
        self._isOptional = True
        self.clicked.connect(self._openMenu)

    def _openMenu(self) -> None:
        menu = CheckableMenu(parent=self, indicatorType=MenuIndicatorType.CHECK)
        if not self._options:
            emptyAct = Action(self.tr("暂无可选项"), menu)
            emptyAct.setEnabled(False)
            menu.addAction(emptyAct)
        else:
            for key, label in self._options:
                act = Action(label, menu, checkable=True)
                act.setChecked(key in self._selected)
                act.toggled.connect(lambda checked, k=key: self._onItemToggled(k, checked))
                menu.addAction(act)
        menu.closedSignal.connect(menu.deleteLater)
        menu.exec(self.mapToGlobal(self.rect().bottomLeft()))

    def _onItemToggled(self, key: str, checked: bool) -> None:
        nextSel = set(self._selected)
        if checked:
            nextSel.add(key)
        else:
            nextSel.discard(key)
        if not nextSel and not self._isOptional:
            return
        self._selected = nextSel
        self.setChecked(bool(self._selected))
        ordered = [k for k, _ in self._options if k in self._selected]
        self.selectionPicked.emit(json.dumps(ordered, ensure_ascii=False))


class _NasDisconnectedRow(QWidget):
    """Clean 46px prompt row inside native DraftCardGroup when NAS is disconnected."""

    openSettingsRequested = Signal()
    reconnectRequested = Signal()

    def __init__(
        self,
        statusText: str = "",
        *,
        canReconnect: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setFixedHeight(46)

        icon = IconWidget(FluentIcon.CLOUD, self)
        icon.setFixedSize(16, 16)

        text = statusText.strip() if statusText and statusText.strip() and statusText.strip() != "未连接" else (
            self.tr("尚未连接到 NAS，请先完成配对与连接")
        )
        label = ElidedLabel(text, self)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(10)
        layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(label, 1, Qt.AlignmentFlag.AlignVCenter)

        if canReconnect:
            retryBtn = PushButton(FluentIcon.SYNC, self.tr("立即重连"), self)
            retryBtn.setFixedHeight(32)
            retryBtn.clicked.connect(self.reconnectRequested.emit)
            layout.addWidget(retryBtn, 0, Qt.AlignmentFlag.AlignVCenter)

        settingsBtn = PrimaryPushButton(FluentIcon.SETTING, self.tr("前往 NAS 设置"), self)
        settingsBtn.setFixedHeight(32)
        settingsBtn.clicked.connect(self.openSettingsRequested.emit)
        layout.addWidget(settingsBtn, 0, Qt.AlignmentFlag.AlignVCenter)

    def paintEvent(self, e) -> None:
        painter = QPainter(self)
        painter.fillRect(0, 0, self.width(), 1, QColor(0, 0, 0, 96 if isDarkTheme() else 24))


class NasDraftCard(QWidget):
    """Compact 35px remote draft card pixel-aligned 1:1 with PC DraftCard + TrackBar + RangeSlider."""

    CARD_HEIGHT = 35
    EXPANDED_HEIGHT = 87
    renameRequested = Signal(str, str)
    controlChanged = Signal(str, str, str)
    trimChanged = Signal(str, int, int)
    selectionChanged = Signal(str, list)
    playlistProbeRequested = Signal(str)
    retryRequested = Signal(str)

    def __init__(
        self,
        item: dict[str, Any],
        loadCover: Callable[[str, Callable[[QPixmap], None]], None],
        loadPreview: Callable[[str, Callable[[dict[str, Any]], None]], None] | None = None,
        dialogParent: Callable[[], QWidget] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._item = item
        self._url = str(item.get("url") or "")
        self._loadCover = loadCover
        self._loadPreview = loadPreview
        self._dialogParent = dialogParent
        self._duration = 0
        self._hasPreview = False
        self._previewLoaded = False
        self._trimButton: TrackButton | None = None
        self._rangeSlider: RangeSlider | None = None
        self._files: list[dict[str, Any]] = []
        self._controlButtons: dict[str, QWidget] = {}
        self._controlSignature: tuple[Any, ...] = ()
        self._coverUrl: str = ""
        self._iconExt: str = ""
        self.setFixedHeight(self.CARD_HEIGHT)
        self._initUI()

    @staticmethod
    def _computeControlSignature(item: dict[str, Any]) -> tuple[Any, ...]:
        packFields = item.get("packFields") if isinstance(item.get("packFields"), dict) else {}
        controls = packFields.get("controls") if isinstance(packFields.get("controls"), list) else []
        ctrlSig = tuple(
            (
                str(c.get("id") or ""),
                bool(c.get("isToggle")),
                bool(c.get("isMultiple")),
                bool(c.get("isOptional")),
            )
            for c in controls
            if isinstance(c, dict) and c.get("id")
        )
        files = item.get("files") if isinstance(item.get("files"), list) else []
        validFiles = [f for f in files if isinstance(f, dict)]
        duration = int(packFields.get("duration") or 0)
        canProbePlaylist = bool(packFields.get("canProbePlaylist"))
        return (ctrlSig, duration > 0, len(validFiles) > 1, canProbePlaylist)

    def _formatSizeText(self, fileSize: int, files: list[dict[str, Any]]) -> str:
        sizeText = toReadableSize(fileSize) if fileSize > 1 else "--"
        if len(files) > 1:
            selectedCount = sum(1 for f in files if f.get("isSelected", True))
            sizeText = self.tr("{0}/{1} 个文件，{2}").format(selectedCount, len(files), sizeText)
        return sizeText

    def _initUI(self) -> None:
        item = self._item
        packFields = item.get("packFields") if isinstance(item.get("packFields"), dict) else {}
        coverUrl = str(packFields.get("coverUrl") or "").strip()
        name = str(item.get("name") or self._url)
        fileSize = int(item.get("fileSize") or 0)
        files = item.get("files") if isinstance(item.get("files"), list) else []
        self._files = [f for f in files if isinstance(f, dict)]
        self._duration = int(packFields.get("duration") or 0)
        startTime = int(packFields.get("startTime") or 0)
        endTime = int(packFields.get("endTime") or 0)
        self._hasPreview = bool(packFields.get("hasPreview"))
        canProbePlaylist = bool(packFields.get("canProbePlaylist"))
        self._coverUrl = coverUrl
        self._iconExt = _fileExtKey(name)
        self._controlSignature = self._computeControlSignature(item)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 2, 10, 2)
        layout.setSpacing(12)

        # 16x16 left icon matching PC DraftCard so nameLabel X-coordinate aligns pixel-for-pixel
        self.iconLabel = ImageLabel(self)
        self.iconLabel.setFixedSize(16, 16)
        self.iconLabel.setImage(_fileIconPixmap(name))
        self.iconLabel.setFixedSize(16, 16)
        if coverUrl:
            self.iconLabel.setBorderRadius(3, 3, 3, 3)
            self._loadCover(coverUrl, self._applyCoverPixmap)
        layout.addWidget(self.iconLabel)

        # Inline editable filename (identical to PC DraftCard)
        self.nameLabel = EditableLabel(name, self)
        self.nameLabel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.nameEdit = LineEdit(self)
        self.nameEdit.setText(name)
        self.nameEdit.hide()
        self.nameEdit.installEventFilter(self)
        self.nameLabel.editRequested.connect(self._startRename)
        self.nameEdit.editingFinished.connect(self._commitRename)

        layout.addWidget(self.nameLabel, 1)
        layout.addWidget(self.nameEdit, 1)

        # File size / multi-file summary (same position as PC DraftCard)
        self.sizeLabel = BodyLabel(self._formatSizeText(fileSize, self._files), self)
        layout.addWidget(self.sizeLabel)

        # Compact native TrackButton / MenuTrackButton controls (spacing=4 matching TrackBar)
        controls = packFields.get("controls") if isinstance(packFields.get("controls"), list) else []
        if controls or self._duration > 0 or len(self._files) > 1 or canProbePlaylist:
            trackRow = QHBoxLayout()
            trackRow.setContentsMargins(0, 0, 0, 0)
            trackRow.setSpacing(4)
            for control in controls:
                if not isinstance(control, dict) or not control.get("id"):
                    continue
                btn = self._buildTrackButton(control)
                if btn is not None:
                    self._controlButtons[str(control.get("id") or "")] = btn
                    trackRow.addWidget(btn)

            if self._duration > 0:
                isTrimmed = startTime > 0 or (0 < endTime < self._duration)
                self._trimButton = TrackButton(FluentIcon.CUT, self)
                self._trimButton.setToolTip(self.tr("截取片段"))
                self._trimButton.setChecked(isTrimmed)
                self._trimButton.clicked.connect(self._onTrimToggled)
                trackRow.addWidget(self._trimButton)

                self._rangeSlider = RangeSlider(
                    self,
                    formatter=toTrimTimeText,
                    parser=parseTimeInput,
                )
                self._rangeSlider.setRange(0, self._duration)
                self._rangeSlider.setValues(startTime, endTime if 0 < endTime <= self._duration else self._duration)
                self._rangeSlider.rangeChanged.connect(self._onRangeChanged)
                self._rangeSlider.setVisible(isTrimmed)
                if isTrimmed:
                    self.setFixedHeight(self.EXPANDED_HEIGHT)
                    layout.setContentsMargins(10, 2, 10, 54)
                    self._ensurePreviewLoaded()

            if len(self._files) > 1:
                selectFilesBtn = TransparentToolButton(FluentIcon.LIBRARY, self)
                selectFilesBtn.setFixedSize(28, 28)
                selectFilesBtn.setToolTip(self.tr("选择文件 / 分P"))
                selectFilesBtn.installEventFilter(ToolTipFilter(selectFilesBtn))
                selectFilesBtn.clicked.connect(self._onSelectFilesClicked)
                trackRow.addWidget(selectFilesBtn)

            if canProbePlaylist:
                playlistBtn = TransparentToolButton(FluentIcon.MENU, self)
                playlistBtn.setFixedSize(28, 28)
                playlistBtn.setToolTip(self.tr("展开播放列表"))
                playlistBtn.installEventFilter(ToolTipFilter(playlistBtn))
                playlistBtn.clicked.connect(lambda: self.playlistProbeRequested.emit(self._url))
                trackRow.addWidget(playlistBtn)

            layout.addLayout(trackRow)

    def _applyCoverPixmap(self, pixmap: QPixmap) -> None:
        if pixmap.isNull():
            return
        scaled = pixmap.scaled(
            self.iconLabel.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.iconLabel.setPixmap(scaled)

    def _startRename(self) -> None:
        self.nameLabel.hide()
        self.nameEdit.setText(self.nameLabel.text())
        self.nameEdit.show()
        self.nameEdit.setFocus()
        self.nameEdit.selectAll()

    def _commitRename(self) -> None:
        newName = self.nameEdit.text().strip()
        oldName = self.nameLabel.text()
        self.nameEdit.hide()
        self.nameLabel.show()
        if newName and newName != oldName:
            self.nameLabel.setText(newName)
            self.renameRequested.emit(self._url, newName)

    def eventFilter(self, obj, event: QEvent) -> bool:
        if (
            obj is getattr(self, "nameEdit", None)
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Escape
        ):
            with QSignalBlocker(self.nameEdit):
                self.nameEdit.hide()
            self.nameLabel.show()
            return True
        return super().eventFilter(obj, event)

    def _buildTrackButton(self, control: dict[str, Any]) -> QWidget | None:
        cid = str(control.get("id") or "")
        title = str(control.get("title") or cid)
        isToggle = bool(control.get("isToggle"))
        isMultiple = bool(control.get("isMultiple"))
        isOptional = bool(control.get("isOptional"))
        options = [o for o in (control.get("options") or []) if isinstance(o, dict)]
        icon = _controlIcon(cid)

        if isToggle:
            isOn = bool(str(control.get("value") or "").strip())
            btn = TrackButton(icon, self)
            btn.setChecked(isOn)
            btn.setToolTip(f"{title}: " + (self.tr("开启") if isOn else self.tr("关闭")))
            if isOn and not isOptional:
                btn.setEnabled(False)
            btn.clicked.connect(lambda _=False, b=btn, c=cid: self._onToggleTrackClicked(b, c))
            return btn

        if isMultiple:
            pairs = [(str(o.get("key") or ""), _formatOptionLabel(o)) for o in options]
            selected = set(_controlSelectedValues(control))
            btn = _MultiSelectTrackButton(icon, self)
            btn.setMultiOptions(pairs, selected, isOptional=isOptional)
            if selected:
                labels = [lbl for k, lbl in pairs if k in selected]
                btn.setToolTip(f"{title}: {', '.join(labels[:3])}" + ("..." if len(labels) > 3 else ""))
            else:
                btn.setToolTip(f"{title}: " + self.tr("未选"))
            btn.selectionPicked.connect(lambda val, c=cid: self.controlChanged.emit(self._url, c, val))
            return btn

        pairs = [(str(o.get("key") or ""), _formatOptionLabel(o)) for o in options]
        currentValue = str(control.get("value") or "").strip()
        btn = MenuTrackButton(icon, self)
        btn.setChecked(bool(currentValue))
        btn.setOptions(pairs, selected=currentValue or None)
        if not pairs:
            btn.setToolTip(f"{title}: --")
            btn.setTrackEnabled(False)
        else:
            matched = next((lbl for k, lbl in pairs if k == currentValue), "")
            btn.setToolTip(f"{title}: {matched}" if matched else f"{title}: " + self.tr("不下载"))
            btn.optionPicked.connect(lambda val, c=cid: self.controlChanged.emit(self._url, c, val))
            if isOptional:
                btn.toggled.connect(
                    lambda checked, c=cid: (not checked) and self.controlChanged.emit(self._url, c, "")
                )
        return btn

    def canUpdateInPlace(self, item: dict[str, Any]) -> bool:
        return (
            str(item.get("url") or "") == self._url
            and self._computeControlSignature(item) == self._controlSignature
        )

    def updateItem(self, item: dict[str, Any]) -> bool:
        """Reconcile remote draft item state in place without destroying child widgets."""
        if not self.canUpdateInPlace(item):
            return False
        self._item = item
        packFields = item.get("packFields") if isinstance(item.get("packFields"), dict) else {}
        coverUrl = str(packFields.get("coverUrl") or "").strip()
        name = str(item.get("name") or self._url)
        fileSize = int(item.get("fileSize") or 0)
        files = item.get("files") if isinstance(item.get("files"), list) else []
        self._files = [f for f in files if isinstance(f, dict)]
        self._duration = int(packFields.get("duration") or 0)
        startTime = int(packFields.get("startTime") or 0)
        endTime = int(packFields.get("endTime") or 0)
        self._hasPreview = bool(packFields.get("hasPreview"))

        newExt = _fileExtKey(name)
        if coverUrl != self._coverUrl:
            self._coverUrl = coverUrl
            self._iconExt = newExt
            if coverUrl:
                self.iconLabel.setBorderRadius(3, 3, 3, 3)
                self._loadCover(coverUrl, self._applyCoverPixmap)
            else:
                self.iconLabel.setBorderRadius(0, 0, 0, 0)
                self.iconLabel.setImage(_fileIconPixmap(name))
                self.iconLabel.setFixedSize(16, 16)
        elif not coverUrl and newExt != self._iconExt:
            self._iconExt = newExt
            self.iconLabel.setImage(_fileIconPixmap(name))
            self.iconLabel.setFixedSize(16, 16)

        if not self.nameEdit.isVisible() and self.nameLabel.text() != name:
            self.nameLabel.setText(name)
            self.nameEdit.setText(name)

        sizeText = self._formatSizeText(fileSize, self._files)
        if self.sizeLabel.text() != sizeText:
            self.sizeLabel.setText(sizeText)

        controls = packFields.get("controls") if isinstance(packFields.get("controls"), list) else []
        for control in controls:
            if not isinstance(control, dict) or not control.get("id"):
                continue
            cid = str(control.get("id") or "")
            btn = self._controlButtons.get(cid)
            if btn is not None:
                self._updateTrackButton(btn, control)

        if self._rangeSlider is not None and self._trimButton is not None and self._duration > 0:
            isTrimmed = startTime > 0 or (0 < endTime < self._duration)
            if getattr(self._rangeSlider, "_dragging", None) is None:
                self._rangeSlider.setRange(0, self._duration)
                self._rangeSlider.setValues(startTime, endTime if 0 < endTime <= self._duration else self._duration)
            if isTrimmed and not self._trimButton.isChecked():
                with QSignalBlocker(self._trimButton):
                    self._trimButton.setChecked(True)
                self._rangeSlider.setVisible(True)
                self.setFixedHeight(self.EXPANDED_HEIGHT)
                self.layout().setContentsMargins(10, 2, 10, 54)
                self._rangeSlider.setGeometry(10, 37, max(0, self.width() - 20), 50)
                self._ensurePreviewLoaded()
                w = self
                while w := w.parentWidget():
                    w.updateGeometry()
        return True

    def _updateTrackButton(self, btn: QWidget, control: dict[str, Any]) -> None:
        cid = str(control.get("id") or "")
        title = str(control.get("title") or cid)
        isToggle = bool(control.get("isToggle"))
        isMultiple = bool(control.get("isMultiple"))
        isOptional = bool(control.get("isOptional"))
        options = [o for o in (control.get("options") or []) if isinstance(o, dict)]

        if isToggle and isinstance(btn, TrackButton):
            isOn = bool(str(control.get("value") or "").strip())
            with QSignalBlocker(btn):
                btn.setChecked(isOn)
            btn.setToolTip(f"{title}: " + (self.tr("开启") if isOn else self.tr("关闭")))
            btn.setEnabled(not (isOn and not isOptional))
            return

        if isMultiple and isinstance(btn, _MultiSelectTrackButton):
            pairs = [(str(o.get("key") or ""), _formatOptionLabel(o)) for o in options]
            selected = set(_controlSelectedValues(control))
            with QSignalBlocker(btn):
                btn.setMultiOptions(pairs, selected, isOptional=isOptional)
            if selected:
                labels = [lbl for k, lbl in pairs if k in selected]
                btn.setToolTip(f"{title}: {', '.join(labels[:3])}" + ("..." if len(labels) > 3 else ""))
            else:
                btn.setToolTip(f"{title}: " + self.tr("未选"))
            return

        if isinstance(btn, MenuTrackButton):
            pairs = [(str(o.get("key") or ""), _formatOptionLabel(o)) for o in options]
            currentValue = str(control.get("value") or "").strip()
            with QSignalBlocker(btn):
                btn.setChecked(bool(currentValue))
                btn.setOptions(pairs, selected=currentValue or None)
                if not pairs:
                    btn.setToolTip(f"{title}: --")
                    btn.setTrackEnabled(False)
                else:
                    btn.setTrackEnabled(True)
                    btn.setChecked(bool(currentValue))
                    matched = next((lbl for k, lbl in pairs if k == currentValue), "")
                    btn.setToolTip(f"{title}: {matched}" if matched else f"{title}: " + self.tr("不下载"))

    def _onToggleTrackClicked(self, btn: TrackButton, controlId: str) -> None:
        nextState = not btn.isChecked()
        btn.setChecked(nextState)
        self.controlChanged.emit(self._url, controlId, "1" if nextState else "")

    def _onTrimToggled(self) -> None:
        if self._trimButton is None or self._rangeSlider is None:
            return
        checked = not self._trimButton.isChecked()
        self._trimButton.setChecked(checked)
        self._rangeSlider.setVisible(checked)
        if checked:
            self.setFixedHeight(self.EXPANDED_HEIGHT)
            self.layout().setContentsMargins(10, 2, 10, 54)
            self._rangeSlider.setGeometry(10, 37, max(0, self.width() - 20), 50)
            self._ensurePreviewLoaded()
        else:
            self.setFixedHeight(self.CARD_HEIGHT)
            self.layout().setContentsMargins(10, 2, 10, 2)
            self._rangeSlider.clear()
            self.trimChanged.emit(self._url, 0, 0)
        w = self
        while w := w.parentWidget():
            w.updateGeometry()

    def _onRangeChanged(self, start: int, end: int) -> None:
        if start <= 0 and end >= self._duration:
            self.trimChanged.emit(self._url, 0, 0)
        else:
            self.trimChanged.emit(self._url, int(start), int(end))

    def _ensurePreviewLoaded(self) -> None:
        if self._previewLoaded or not self._hasPreview or self._loadPreview is None:
            return
        self._previewLoaded = True
        self._loadPreview(self._url, self._applyPreviewData)

    def _applyPreviewData(self, preview: dict[str, Any]) -> None:
        if self._rangeSlider is None or not isinstance(preview, dict):
            return
        sheets = preview.get("sheets")
        if not isinstance(sheets, list) or not sheets:
            return
        loadedSheets: list[dict[str, Any]] = [
            {
                "url": str(s.get("url") or ""),
                "columns": max(1, int(s.get("columns") or 1)),
                "rows": max(1, int(s.get("rows") or 1)),
                "times": [int(t) for t in (s.get("times") or [])],
                "pixmap": None,
                "loading": False,
            }
            for s in sheets
            if isinstance(s, dict) and s.get("url")
        ]
        if not loadedSheets:
            return

        def provider(value: int) -> QPixmap | None:
            chosen = None
            frameIdx = 0
            for sh in loadedSheets:
                times = sh["times"]
                if not times:
                    continue
                idx = bisect_right(times, value) - 1
                if idx >= 0:
                    chosen = sh
                    frameIdx = min(idx, sh["columns"] * sh["rows"] - 1)
            if chosen is None:
                chosen = loadedSheets[0]
                frameIdx = 0
            pix = chosen["pixmap"]
            if pix is None:
                if not chosen["loading"]:
                    chosen["loading"] = True

                    def onSheetPix(pm: QPixmap, target=chosen) -> None:
                        target["pixmap"] = pm

                    self._loadCover(chosen["url"], onSheetPix)
                return None
            if pix.isNull():
                return None
            fw = pix.width() // chosen["columns"]
            fh = pix.height() // chosen["rows"]
            if fw <= 0 or fh <= 0:
                return None
            col = frameIdx % chosen["columns"]
            row = frameIdx // chosen["columns"]
            return pix.copy(col * fw, row * fh, fw, fh)

        self._rangeSlider.setPreviewProvider(provider)

    def _onSelectFilesClicked(self) -> None:
        if not self._files:
            return
        parentWin = self._dialogParent() if callable(self._dialogParent) else self.window()
        dialog = _NasFileSelectDialog(self._files, parent=parentWin)
        if dialog.exec():
            selected = dialog.selectedIndexes()
            if selected:
                self.selectionChanged.emit(self._url, selected)
        dialog.deleteLater()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._rangeSlider is not None:
            self._rangeSlider.setGeometry(10, 37, max(0, self.width() - 20), 50)

    def paintEvent(self, e) -> None:
        painter = QPainter(self)
        painter.fillRect(0, 0, self.width(), 1, QColor(0, 0, 0, 96 if isDarkTheme() else 24))


class NasDraftController(QObject):
    """Zero-invasive controller reusing TaskDraftDialog's native DraftCardGroup & OptionCardGroup in place."""

    def __init__(
        self,
        pack: Any,
        dialog: TaskDraftDialog,
        openNasSettings: Callable[[], None],
    ) -> None:
        super().__init__(dialog)
        self._pack = pack
        self._cluster = pack.cluster
        self._selectedServerId: str = ""
        self._config = pack.config
        self._runner = pack.services.coroutineRunner if pack.services is not None else None
        self._dialog = dialog
        self._openNasSettings = openNasSettings
        self._mode = "pc"
        self._lastSentUrls: list[str] = []
        self._lastUrlTextLen = 0
        self._confirming = False

        self._coverCache: dict[str, QPixmap] = {}
        self._coverPending: dict[str, list[Callable[[QPixmap], None]]] = {}

        # Native option cards inside dialog.optionGroup (reused in-place for zero height/font drift!)
        cards = getattr(dialog.optionGroup, "_cards", [])
        self._folderCard = cards[0] if len(cards) >= 1 else None
        self._picker = getattr(self._folderCard, "folderPicker", None)
        self._subworkerCard = cards[1] if len(cards) >= 2 else None
        self._slider = getattr(self._subworkerCard, "slider", None)

        self._savedPcFolder = self._picker.path() if self._picker is not None else ""
        self._savedPcSubworker = self._slider.value() if self._slider is not None else int(cfg.preBlockNum.value or 8)

        self._nasParseTimer = QTimer(self)
        self._nasParseTimer.setSingleShot(True)
        self._nasParseTimer.setInterval(200)
        self._nasParseTimer.timeout.connect(self._sendUrlsToNas)

        self._subworkerTimer = QTimer(self)
        self._subworkerTimer.setSingleShot(True)
        self._subworkerTimer.setInterval(120)
        self._subworkerTimer.timeout.connect(self._commitNasSubworkerCount)

        self._origAccept = dialog._accept
        self._origDone = dialog.done

        self._initUI()
        self._bind()
        self._refreshServerCombo()
        self._applyInitialMode()

    @property
    def _client(self):
        if self._selectedServerId:
            c = self._cluster.clientById(self._selectedServerId)
            if c is not None:
                return c
        return self._cluster.activeClient

    def _isMultiServer(self) -> bool:
        return self._cluster.isMultiServer

    def _currentLastFolder(self) -> str:
        return (
            self._client.lastFolder
            or str(self._config.lastNasFolder.value or "").strip()
            or self._client.defaultRoot
        )

    def _notify(
        self,
        kind: str,
        title: str,
        content: str = "",
        *,
        duration: int = 4000,
        parent: QWidget | None = None,
    ) -> None:
        showInfoBar(parent or self._dialog._dialogParent(), kind, title, content, duration=duration)

    def _initUI(self) -> None:
        self.targetSwitch = SegmentedWidget(self._dialog)
        self.targetSwitch.addItem("pc", self.tr("PC"))
        self.targetSwitch.addItem("nas", self.tr("NAS"))
        self.targetSwitch.setFixedHeight(28)
        self.targetSwitch.setMinimumWidth(110)

        self.serverCombo = ComboBox(self._dialog)
        self.serverCombo.setFixedHeight(26)
        self.serverCombo.setMinimumWidth(120)
        self.serverCombo.setMaximumWidth(180)
        self.serverCombo.setIconSize(QSize(12, 12))
        self.serverCombo.hide()

        # Insert vertically centered right after titleLabel so headerLayout height never changes
        titleIdx = self._dialog.headerLayout.indexOf(self._dialog.titleLabel)
        insertAt = titleIdx + 1 if titleIdx >= 0 else 1
        self._dialog.headerLayout.insertSpacing(insertAt, 12)
        self._dialog.headerLayout.insertWidget(insertAt + 1, self.targetSwitch, 0, Qt.AlignmentFlag.AlignVCenter)
        self._dialog.headerLayout.insertWidget(insertAt + 2, self.serverCombo, 0, Qt.AlignmentFlag.AlignVCenter)

    def _bind(self) -> None:
        self.targetSwitch.currentItemChanged.connect(self._onModeChanged)
        self.serverCombo.currentIndexChanged.connect(self._onServerComboChanged)
        self._dialog.urlEdit.textChanged.connect(self._onUrlTextChanged)

        self._cluster.serversChanged.connect(self._refreshServerCombo)
        self._cluster.connectionChanged.connect(self._onClusterConnectionChanged)
        self._cluster.draftChanged.connect(self._onClusterDraftChanged)

        # Rewire DraftCardGroup.refreshRequested
        try:
            self._dialog.draftGroup.refreshRequested.disconnect()
        except RuntimeError:
            pass
        self._dialog.draftGroup.refreshRequested.connect(self._onDraftRefreshRequested)

        # Rewire native OutputFolderCard.folderPicker controls
        if self._picker is not None:
            for sig in (
                self._picker.browseButton.clicked,
                self._picker.menuAction.triggered,
                self._picker.lineEdit.editingFinished,
            ):
                try:
                    sig.disconnect()
                except RuntimeError:
                    pass
            self._picker.browseButton.clicked.connect(self._onFolderBrowseClicked)
            self._picker.menuAction.triggered.connect(self._onFolderMenuTriggered)
            self._picker.lineEdit.editingFinished.connect(self._onFolderEditingFinished)

        # Listen to native SubworkerCountCard.slider for NAS sync
        if self._slider is not None:
            self._slider.valueChanged.connect(self._onSliderValueChanged)

        # Rewire downloadButton & cancelButton signals directly
        for sig in (
            self._dialog.downloadButton.clicked,
            self._dialog.downloadButton.dropDownClicked,
            self._dialog.cancelButton.clicked,
        ):
            try:
                sig.disconnect()
            except RuntimeError:
                pass
        self._dialog.downloadButton.clicked.connect(lambda _checked=False: self._wrappedAccept(autoStart=True))
        self._dialog.downloadButton.dropDownClicked.connect(lambda _checked=False: self._wrappedAccept(autoStart=False))
        self._dialog.cancelButton.clicked.connect(lambda _checked=False: self._wrappedDone(QDialog.DialogCode.Rejected))

        self._dialog._accept = self._wrappedAccept
        self._dialog.done = self._wrappedDone

    def _resolvePreferredTarget(self) -> tuple[str, str]:
        """Return (mode: 'pc'|'nas', serverId)."""
        resolved = self._config.resolveDefaultTarget(self._cluster.profiles)
        if resolved == "pc":
            return "pc", self._selectedServerId or self._cluster.activeServerId
        if self._cluster.clientById(resolved) is not None:
            return "nas", resolved
        return "nas", self._cluster.activeServerId

    def _refreshServerCombo(self) -> None:
        self._selectedServerId = populateServerCombo(
            self.serverCombo, self._cluster, self._selectedServerId or self._cluster.activeServerId
        )
        self.serverCombo.setVisible(self._mode == "nas" and self._isMultiServer())

    def _onServerComboChanged(self, index: int) -> None:
        if index < 0:
            return
        serverId = str(self.serverCombo.itemData(index) or "")
        if not serverId or serverId == self._selectedServerId:
            return
        self._selectedServerId = serverId
        self._lastSentUrls = []
        if self._mode != "nas":
            return
        self._nasParseTimer.stop()
        self._subworkerTimer.stop()
        self._dialog.progressBar.hide()
        self._applyNasOptionsEnabled(self._client.isConnected)
        if self._client.isConnected:
            self._ensureRootsLoaded()
            draftState = self._client.draftState
            self._syncNasOptionWidgets(draftState)
            lastFolder = self._currentLastFolder()
            if lastFolder:
                self._client.runAsync(self._client.setDraftOutputFolder(lastFolder), owner=self)
            self._renderNasDraft(draftState)
            if self._dialog._urls():
                self._sendUrlsToNas()
        else:
            self._renderNasDisconnected()

    def _applyInitialMode(self) -> None:
        mode, serverId = self._resolvePreferredTarget()
        if serverId:
            self._selectedServerId = serverId
            self._refreshServerCombo()
        self.targetSwitch.setCurrentItem(mode)
        self._setMode(mode)

    def onDialogShown(self) -> None:
        self._lastUrlTextLen = len(self._dialog.urlEdit.toPlainText())
        # Refresh saved PC defaults after TaskDraftDialog.optionGroup.reset() ran
        if self._mode == "pc":
            if self._picker is not None:
                self._savedPcFolder = self._picker.path()
            if self._slider is not None:
                self._savedPcSubworker = self._slider.value()
        mode, serverId = self._resolvePreferredTarget()
        if not self._dialog._urls():
            self._lastSentUrls = []
            if serverId:
                self._selectedServerId = serverId
            self._refreshServerCombo()
            self.targetSwitch.setCurrentItem(mode)
            self._setMode(mode)
        elif self._mode == "nas" and self._client.isConnected:
            self._refreshServerCombo()
            self._syncNasOptionWidgets(self._client.draftState)
            self._nasParseTimer.start(50)

    def _onModeChanged(self, routeKey: str) -> None:
        self._setMode("nas" if routeKey == "nas" else "pc")

    def _setMode(self, mode: str) -> None:
        prevMode = self._mode
        self._mode = mode
        isNas = mode == "nas"

        self._dialog.importButton.setVisible((not isNas) and bool(getattr(self._dialog, "_fileTypes", None)))
        self.serverCombo.setVisible(isNas and self._isMultiServer())

        if isNas:
            if prevMode != "nas":
                if self._picker is not None:
                    self._savedPcFolder = self._picker.path()
                if self._slider is not None:
                    self._savedPcSubworker = self._slider.value()

            self._dialog._parseTimer.stop()
            self._dialog.progressBar.hide()
            self._applyNasOptionsEnabled(self._client.isConnected)

            if self._client.isConnected:
                self._ensureRootsLoaded()
                draftState = self._client.draftState
                self._syncNasOptionWidgets(draftState)
                lastFolder = self._currentLastFolder()
                if lastFolder:
                    self._client.runAsync(self._client.setDraftOutputFolder(lastFolder), owner=self)
                self._renderNasDraft(draftState)
                if self._dialog._urls():
                    self._sendUrlsToNas()
            else:
                self._renderNasDisconnected()
        else:
            self._nasParseTimer.stop()
            self._subworkerTimer.stop()
            self._dialog.progressBar.hide()
            self._applyNasOptionsEnabled(True)

            if prevMode == "nas":
                if self._picker is not None:
                    self._picker.lineEdit.setPlaceholderText("")
                    if self._savedPcFolder:
                        with QSignalBlocker(self._picker.lineEdit):
                            self._picker.setPath(self._savedPcFolder)
                if self._slider is not None:
                    self._setSliderSilently(self._savedPcSubworker)

            self._restorePcDraftCards()
            if self._dialog._urls():
                self._dialog._parseTimer.start()

    def _applyNasOptionsEnabled(self, enabled: bool) -> None:
        if self._picker is not None:
            self._picker.setEnabled(enabled)
        if self._slider is not None:
            self._slider.setEnabled(enabled)

    def _setSliderSilently(self, value: int) -> None:
        if self._slider is None:
            return
        clamped = max(self._slider.minimum(), min(self._slider.maximum(), int(value)))
        with QSignalBlocker(self._slider):
            self._slider.setValue(clamped)
        if self._subworkerCard is not None and hasattr(self._subworkerCard, "valueLabel"):
            self._subworkerCard.valueLabel.setNum(clamped)

    def _syncNasOptionWidgets(self, draftState: dict[str, Any]) -> None:
        if self._picker is not None:
            folder = (
                (str(draftState.get("outputFolder") or "") if isinstance(draftState, dict) else "")
                or self._currentLastFolder()
            )
            if folder:
                with QSignalBlocker(self._picker.lineEdit):
                    self._picker.setPath(folder)
        if isinstance(draftState, dict) and draftState.get("subworkerCount") is not None:
            try:
                self._setSliderSilently(int(draftState["subworkerCount"]))
            except (TypeError, ValueError):
                pass

    def _ensureRootsLoaded(self) -> None:
        if not self._client.isConnected:
            return
        if not self._client.roots:
            self._client.runAsync(
                self._client.fetchRoots(),
                done=lambda _: self._mode == "nas" and self._syncNasOptionWidgets(self._client.draftState),
                owner=self,
            )

    def _clearDraftGroup(self) -> None:
        """Synchronously hide and detach all cards in DraftCardGroup to prevent 1-frame ghost overlap."""
        group = self._dialog.draftGroup
        while group.scrollLayout.count():
            child = group.scrollLayout.takeAt(0)
            w = child.widget() if child is not None else None
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        for w in list(group._cardByUrl.values()):
            try:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            except RuntimeError:
                pass
        group._cardByUrl.clear()
        group.updateGeometry()
        group.scrollWidget.updateGeometry()
        group.update()

    def _restorePcDraftCards(self) -> None:
        self._clearDraftGroup()
        for item in self._dialog._draft.items():
            if item.task is not None:
                self._dialog._onParseSucceeded(item.url, item.task)
            elif item.error is not None:
                self._dialog._onParseFailed(item.url, item.error)
        self._dialog._refreshStats()

    def _renderNasDisconnected(self) -> None:
        self._clearDraftGroup()
        if self._picker is not None:
            lastNas = self._client.lastFolder or str(self._config.lastNasFolder.value or "").strip()
            self._picker.lineEdit.setPlaceholderText(self.tr("未连接 NAS"))
            with QSignalBlocker(self._picker.lineEdit):
                self._picker.setPath(lastNas)

        row = _NasDisconnectedRow(
            statusText=self._client.statusText,
            canReconnect=self._client.hasCredentials,
            parent=self._dialog.draftGroup.scrollWidget,
        )
        row.openSettingsRequested.connect(self._onOpenNasSettings)
        row.reconnectRequested.connect(self._onReconnectNas)
        self._dialog.draftGroup.addCard("__nas_disconnected__", row)
        self._dialog.draftGroup.updateStats(0, 0, 0)

    def _onReconnectNas(self) -> None:
        self._client.runAsync(self._client.connect(), owner=self)

    def _renderNasDraft(self, draftState: dict[str, Any]) -> None:
        if self._mode != "nas":
            return
        if not self._client.isConnected:
            self._renderNasDisconnected()
            return

        items = draftState.get("items") if isinstance(draftState, dict) else []
        if not isinstance(items, list):
            items = []

        isBusy = any(isinstance(it, dict) and it.get("isParsing") for it in items)
        self._dialog.progressBar.setVisible(isBusy)
        self._syncNasOptionWidgets(draftState)

        renderEntries: list[tuple[str, str, dict[str, Any]]] = []
        successCount = 0
        failCount = 0
        totalSize = 0

        for item in items:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "")
            if not url or item.get("isParsing"):
                # Match PC behavior: do not insert placeholder cards while parsing; progressBar indicates busy
                continue
            if item.get("error"):
                failCount += 1
                renderEntries.append((url, "failed", item))
            else:
                successCount += 1
                fs = int(item.get("fileSize") or 0)
                if fs > 0:
                    totalSize += fs
                renderEntries.append((url, "nas", item))

        group = self._dialog.draftGroup
        existingKeys = list(group._cardByUrl.keys())
        newKeys = [u for u, _, _ in renderEntries]
        canReconcile = existingKeys == newKeys and len(newKeys) == len(set(newKeys))
        if canReconcile:
            for url, kind, item in renderEntries:
                card = group._cardByUrl.get(url)
                if kind == "nas":
                    if not (isinstance(card, NasDraftCard) and card.canUpdateInPlace(item)):
                        canReconcile = False
                        break
                else:
                    if not isinstance(card, FailedDraftCard):
                        canReconcile = False
                        break

        if canReconcile:
            for url, kind, item in renderEntries:
                card = group._cardByUrl[url]
                if kind == "nas":
                    assert isinstance(card, NasDraftCard)
                    card.updateItem(item)
                else:
                    assert isinstance(card, FailedDraftCard)
                    errMsg = _formatRemoteError(item.get("error"))
                    if card.reasonLabel.text() != errMsg:
                        card.reasonLabel.setText(errMsg)
            group.updateStats(successCount, failCount, totalSize)
            return

        self._clearDraftGroup()
        for url, kind, item in renderEntries:
            if kind == "failed":
                errMsg = _formatRemoteError(item.get("error"))
                card = FailedDraftCard(url, errMsg, group.scrollWidget)
                card.refreshRequested.connect(lambda u=url: self._onRetryUrl(u))
                group.addCard(url, card)
                continue

            card = NasDraftCard(
                item,
                self._loadCover,
                loadPreview=self._loadPreview,
                dialogParent=self._dialog._dialogParent,
                parent=group.scrollWidget,
            )
            card.renameRequested.connect(self._onRenameRequested)
            card.controlChanged.connect(self._onControlChanged)
            card.trimChanged.connect(self._onTrimChanged)
            card.selectionChanged.connect(self._onSelectionChanged)
            card.playlistProbeRequested.connect(self._onPlaylistProbeRequested)
            card.retryRequested.connect(self._onRetryUrl)
            group.addCard(url, card)

        group.updateStats(successCount, failCount, totalSize)

    # ── Native option card handlers (PC passthrough vs NAS remote) ──

    def _onFolderBrowseClicked(self) -> None:
        if self._mode != "nas":
            if self._picker is not None:
                self._picker._onBrowseClicked()
            return
        if not self._client.isConnected:
            return
        initial = (
            (self._picker.path() if self._picker is not None else "")
            or str(self._config.lastNasFolder.value or "").strip()
            or self._client.defaultRoot
        )
        dialog = NasFolderDialog(self._client, self._runner, initialPath=initial, parent=self._dialog._dialogParent())
        if dialog.exec():
            chosen = dialog.selectedPath().strip()
            if chosen:
                self._applyNasOutputFolder(chosen)
        dialog.deleteLater()

    def _onFolderMenuTriggered(self) -> None:
        if self._mode != "nas":
            if self._picker is not None:
                self._picker._openMenu()
            return
        if not self._client.isConnected or self._picker is None:
            return
        roots = self._client.roots
        menu = RoundMenu(parent=self._picker)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.setItemHeight(MENU_ROW_HEIGHT)
        width = self._picker.lineEdit.width()

        if not roots:
            caption = CaptionLabel(self.tr("暂无可用共享目录"))
            caption.setTextColor(QColor(96, 96, 96), QColor(206, 206, 206))
            menu.addWidget(self._picker._buildRow(self.tr("请点击右侧浏览"), caption, width))
        else:
            for root in roots:
                path = str(root.get("path") or "")
                if not path:
                    continue
                free = root.get("freeBytes")
                trailingText = toReadableSize(free) if isinstance(free, (int, float)) and free > 0 else (
                    self.tr("默认") if root.get("isDefault") else ""
                )
                caption = CaptionLabel(trailingText)
                caption.setTextColor(QColor(96, 96, 96), QColor(206, 206, 206))
                menu.addWidget(
                    self._picker._buildRow(path, caption, width),
                    onClick=lambda _checked=False, p=path: self._applyNasOutputFolder(p),
                )

        menu.exec(self._picker.lineEdit.mapToGlobal(QPoint(0, self._picker.lineEdit.height())))

    def _onFolderEditingFinished(self) -> None:
        if self._mode != "nas":
            if self._picker is not None:
                self._picker._onEditingFinished()
            return
        if self._picker is None or not self._client.isConnected:
            return
        if not self._picker.lineEdit.isModified():
            return
        folder = self._picker.path()
        if folder:
            self._applyNasOutputFolder(folder)

    def _applyNasOutputFolder(self, folder: str) -> None:
        if self._picker is not None:
            with QSignalBlocker(self._picker.lineEdit):
                self._picker.setPath(folder)
        self._cluster.updateServer(self._client.profileId, lastFolder=folder)
        cfg.set(self._config.lastNasFolder, folder)
        self._client.runAsync(
            self._client.setDraftOutputFolder(folder),
            failed=lambda err: self._notify("error", self.tr("设置 NAS 目录失败"), str(err)),
            owner=self,
        )

    def _onSliderValueChanged(self, _value: int) -> None:
        if self._mode == "nas" and self._client.isConnected:
            self._subworkerTimer.start()

    def _commitNasSubworkerCount(self) -> None:
        if self._mode != "nas" or not self._client.isConnected or self._slider is None:
            return
        self._client.runAsync(
            self._client.setDraftSubworkerCount(int(self._slider.value())),
            failed=lambda err: self._notify("error", self.tr("设置预分配线程数失败"), str(err)),
            owner=self,
        )

    # ── URL parsing & remote draft mutations ──

    def _onDraftRefreshRequested(self) -> None:
        if self._mode != "nas":
            self._dialog._draft.refreshFailed()
            return
        self._retryAllUrls()

    def _onUrlTextChanged(self) -> None:
        text = self._dialog.urlEdit.toPlainText()
        delta = len(text) - self._lastUrlTextLen
        self._lastUrlTextLen = len(text)
        if self._mode != "nas":
            return
        self._dialog._parseTimer.stop()
        if not self._client.isConnected:
            return
        if self._dialog._urls():
            self._dialog.progressBar.show()
        isPastedUrl = delta >= 8 and any(scheme in text for scheme in ("://", "magnet:", "ed2k:"))
        self._nasParseTimer.start(50 if isPastedUrl else 200)

    def _retryAllUrls(self) -> None:
        if not self._client.isConnected:
            return
        draftState = self._client.draftState
        items = draftState.get("items") if isinstance(draftState, dict) else []
        hasFailed = any(isinstance(it, dict) and it.get("error") for it in (items or []))
        if hasFailed and self._dialog._urls() == self._lastSentUrls:
            self._dialog.progressBar.show()
            self._client.runAsync(
                self._client.rpc("refreshDraft", "", "remote"),
                failed=self._onNasParseFailed,
                owner=self,
            )
            return
        self._lastSentUrls = []
        self._sendUrlsToNas()

    def _onRetryUrl(self, url: str) -> None:
        if not self._client.isConnected or not url:
            return
        self._dialog.progressBar.show()
        self._client.runAsync(
            self._client.rpc("refreshDraft", url, "remote"),
            failed=self._onNasParseFailed,
            owner=self,
        )

    def _sendUrlsToNas(self) -> None:
        if self._mode != "nas" or not self._client.isConnected:
            return
        urls = self._dialog._urls()
        if urls == self._lastSentUrls:
            return
        self._lastSentUrls = list(urls)
        if not urls:
            self._dialog.progressBar.hide()
            self._client.runAsync(self._client.clearDraft(), owner=self)
            return
        self._dialog.progressBar.show()
        self._client.runAsync(
            self._client.parseUrls(urls),
            failed=self._onNasParseFailed,
            owner=self,
        )

    def _onNasParseFailed(self, error: Exception) -> None:
        self._dialog.progressBar.hide()
        self._notify("error", self.tr("NAS 解析失败"), _formatRemoteError(error))

    def _loadCover(self, mediaUrl: str, callback: Callable[[QPixmap], None]) -> None:
        cached = self._coverCache.get(mediaUrl)
        if cached is not None:
            callback(cached)
            return
        if mediaUrl in self._coverPending:
            self._coverPending[mediaUrl].append(callback)
            return
        self._coverPending[mediaUrl] = [callback]

        def onLoaded(data: bytes | None) -> None:
            callbacks = self._coverPending.pop(mediaUrl, [])
            if not data:
                return
            pix = QPixmap()
            if not pix.loadFromData(data):
                return
            if len(self._coverCache) >= 64:
                self._coverCache.pop(next(iter(self._coverCache)))
            self._coverCache[mediaUrl] = pix
            for cb in callbacks:
                try:
                    cb(pix)
                except RuntimeError:
                    pass

        self._client.runAsync(
            self._client.fetchMediaBytes(mediaUrl),
            done=onLoaded,
            failed=lambda _: self._coverPending.pop(mediaUrl, None),
            owner=self,
        )

    def _loadPreview(self, url: str, callback: Callable[[dict[str, Any]], None]) -> None:
        def onLoaded(data: Any) -> None:
            if isinstance(data, dict):
                try:
                    callback(data)
                except RuntimeError:
                    pass

        self._client.runAsync(self._client.draftPreview(url), done=onLoaded, owner=self)

    def _onRenameRequested(self, url: str, newName: str) -> None:
        self._client.runAsync(self._client.setDraft(url, "setName", newName), owner=self)

    def _onControlChanged(self, url: str, controlId: str, value: str) -> None:
        self._client.runAsync(self._client.setDraft(url, "setControl", (controlId, value)), owner=self)

    def _onTrimChanged(self, url: str, start: int, end: int) -> None:
        self._client.runAsync(self._client.setDraft(url, "setTrim", (start, end)), owner=self)

    def _onSelectionChanged(self, url: str, indexes: list[int]) -> None:
        csv = ",".join(str(i) for i in indexes)
        self._client.runAsync(self._client.setDraft(url, "setSelection", csv), owner=self)

    def _onPlaylistProbeRequested(self, url: str) -> None:
        self._client.runAsync(self._client.setDraft(url, "probe", "playlist"), owner=self)

    def _onClusterConnectionChanged(self, serverId: str, connected: bool, status: str) -> None:
        self._refreshServerCombo()
        if serverId == self._client.profileId:
            self._onConnectionChanged(connected, status)

    def _onClusterDraftChanged(self, serverId: str, draftState: dict[str, Any]) -> None:
        if serverId == self._client.profileId:
            self._onDraftChanged(draftState)

    def _onConnectionChanged(self, connected: bool, _status: str) -> None:
        if self._mode != "nas":
            return
        self._applyNasOptionsEnabled(connected)
        if connected:
            self._ensureRootsLoaded()
            self._syncNasOptionWidgets(self._client.draftState)
            if self._dialog._urls():
                self._lastSentUrls = []
                self._sendUrlsToNas()
            else:
                self._renderNasDraft(self._client.draftState)
        else:
            self._renderNasDisconnected()

    def _onDraftChanged(self, draftState: dict[str, Any]) -> None:
        if self._mode == "nas":
            self._renderNasDraft(draftState)

    def _onOpenNasSettings(self) -> None:
        self._wrappedDone(QDialog.DialogCode.Rejected)
        self._openNasSettings()

    # ── Download / Cancel interception ──

    def _wrappedAccept(self, autoStart: bool = True) -> None:
        if self._mode != "nas":
            self._origAccept(autoStart=autoStart)
            return
        if self._confirming:
            return
        if not self._client.isConnected:
            self._notify("warning", self.tr("未连接到 NAS"), self.tr("请先前往 NAS 设置完成连接"), duration=3000)
            return

        draftState = self._client.draftState
        items = draftState.get("items") if isinstance(draftState, dict) else []
        if any(isinstance(it, dict) and it.get("isParsing") for it in (items or [])):
            self._notify("info", self.tr("正在解析链接"), self.tr("请等待飞牛 NAS 解析完成后再点击下载"), duration=2500)
            return

        readyItems = [
            it for it in (items or [])
            if isinstance(it, dict) and not it.get("isParsing") and not it.get("error")
        ]
        if not readyItems:
            if self._dialog._urls():
                self._lastSentUrls = []
                self._sendUrlsToNas()
            self._notify(
                "warning",
                self.tr("暂无可提交的 NAS 任务"),
                self.tr("请等待解析完成或检查链接是否有效"),
                duration=3000,
            )
            return

        self._confirming = True
        self._dialog.downloadButton.setEnabled(False)
        self._client.runAsync(
            self._client.confirmDraft(autoStart=autoStart),
            done=lambda remaining: self._onConfirmDone(remaining),
            failed=self._onConfirmFailed,
            owner=self,
        )

    def _onConfirmDone(self, remaining: Any) -> None:
        self._confirming = False
        self._dialog.downloadButton.setEnabled(True)
        if isinstance(remaining, list) and remaining:
            self._dialog.urlEdit.setPlainText("\n".join(str(u) for u in remaining))
            self._notify(
                "warning",
                self.tr("部分任务未能提交到 NAS"),
                self.tr("仍有 {0} 个链接未完成提交，请检查保存目录权限或解析错误").format(len(remaining)),
                duration=5000,
            )
            return
        self._lastSentUrls = []
        self._closeDialogCleanly(QDialog.DialogCode.Accepted)
        self._notify(
            "success",
            self.tr("已提交至飞牛 NAS"),
            self.tr("可在下载任务列表中实时查看 NAS 下载进度"),
            duration=3000,
            parent=self._dialog.window(),
        )

    def _onConfirmFailed(self, error: Exception) -> None:
        self._confirming = False
        self._dialog.downloadButton.setEnabled(True)
        self._notify("error", self.tr("提交 NAS 任务失败"), str(error), duration=5000)

    def _wrappedDone(self, code: int, autoStart: bool = True) -> None:
        if self._mode != "nas":
            self._origDone(code, autoStart=autoStart)
            return
        self._nasParseTimer.stop()
        self._subworkerTimer.stop()
        self._lastSentUrls = []
        if code != QDialog.DialogCode.Accepted and self._client.isConnected:
            self._client.runAsync(self._client.clearDraft(), owner=self)
        self._closeDialogCleanly(code)

    def _closeDialogCleanly(self, code: int) -> None:
        self._dialog.urlEdit.clear()
        self._lastUrlTextLen = 0
        self._dialog._parseTimer.stop()
        self._dialog.progressBar.hide()
        self._clearDraftGroup()
        self._dialog.draftGroup.updateStats(0, 0, 0)
        if getattr(self._dialog, "_isStandalone", False):
            self._dialog._standaloneWrapper.hide()
        else:
            MessageBoxBase.done(self._dialog, code)
