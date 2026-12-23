# SPDX-License-Identifier: MIT
"""回放步骤进度面板（浮层卡片）

回放 / 录制演示视频时的浮动进度面板，支持三种形态：

- `full`   完整卡片：标题栏 + 进度条 + 步骤列表 + 暂停/停止
- `mini`   迷你胶囊：只显示「回放 3/12」，点击展开，可拖拽
- `hidden` 完全不显示（录制演示视频时使用，避免挡住界面）

面板不抢焦点（`WA_ShowWithoutActivating` + `WindowDoesNotAcceptFocus`），
自动回放过程中不会打断侧栏输入、画布拖拽等操作。
"""

from typing import List, Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QFrame, QGraphicsDropShadowEffect,
)

try:
    from core.common.theme_manager import is_dark as isDarkTheme
except Exception:  # pragma: no cover - 主题探测失败时按深色处理

    def isDarkTheme() -> bool:
        return True


# ---------------------------------------------------------------------------
# 配色
# ---------------------------------------------------------------------------

DARK = {
    "card": "#1c1d24",
    "border": "#31333d",
    "title": "#e8e9ee",
    "text": "#d6d8e0",
    "sub": "#8f95a3",
    "track": "#2a2c35",
    "accent": "#22d3ee",
    "ok": "#34d399",
    "fail": "#f87171",
    "btn": "#272932",
    "btn_hover": "#333644",
    "running_bg": "rgba(34, 211, 238, 26)",
}

LIGHT = {
    "card": "#ffffff",
    "border": "#e4e6eb",
    "title": "#1f2328",
    "text": "#3d4249",
    "sub": "#7b8291",
    "track": "#eceef2",
    "accent": "#0891b2",
    "ok": "#059669",
    "fail": "#dc2626",
    "btn": "#f3f4f7",
    "btn_hover": "#e7e9ef",
    "running_bg": "rgba(8, 145, 178, 22)",
}

SHADOW_MARGIN = 14  # 顶层窗口留给投影的边距
CARD_WIDTH = 296


def _palette() -> dict:
    return DARK if isDarkTheme() else LIGHT


def _ui_font() -> QFont:
    font = QFont()
    font.setFamilies(["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "sans-serif"])
    return font


# ---------------------------------------------------------------------------
# 小组件
# ---------------------------------------------------------------------------


class _ProgressLine(QWidget):
    """3px 圆角进度条（自绘）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(3)
        self._value = 0

    def set_value(self, value: int):
        self._value = max(0, min(100, int(value)))
        self.update()

    def paintEvent(self, event):
        c = _palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect()
        radius = rect.height() / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(c["track"]))
        p.drawRoundedRect(rect, radius, radius)
        if self._value > 0:
            w = max(int(rect.width() * self._value / 100.0), int(rect.height()))
            p.setBrush(QColor(c["accent"]))
            p.drawRoundedRect(rect.adjusted(0, 0, w - rect.width(), 0), radius, radius)


class StepItemWidget(QWidget):
    """单个步骤项：状态字形 + 描述（超长省略）。"""

    def __init__(self, index: int, action: str, description: str, parent=None):
        super().__init__(parent)
        self._index = index
        self._action = action
        self._full_text = description or action or ""
        self._state = "pending"  # pending / running / completed / failed
        self._setup_ui()
        self._update_style()

    def _setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 3, 8, 3)
        layout.setSpacing(8)

        self._state_label = QLabel("")
        self._state_label.setFixedWidth(12)
        self._state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._state_label)

        self._desc_label = QLabel(self._full_text)
        self._desc_label.setToolTip(self._full_text)
        self._desc_label.setMinimumWidth(0)
        layout.addWidget(self._desc_label, 1)

    def set_state(self, state: str):
        """设置步骤状态: pending / running / completed / failed"""
        self._state = state
        self._update_style()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elide()

    def _apply_elide(self):
        metrics = QFontMetrics(self._desc_label.font())
        avail = max(self._desc_label.width() - 2, 40)
        self._desc_label.setText(
            metrics.elidedText(self._full_text, Qt.TextElideMode.ElideRight, avail)
        )

    def _update_style(self):
        c = _palette()
        glyph, color, weight = "·", c["sub"], QFont.Weight.Normal
        bg = "transparent"
        if self._state == "running":
            glyph, color, weight = "▶", c["accent"], QFont.Weight.DemiBold
            bg = c["running_bg"]
        elif self._state == "completed":
            glyph, color = "✓", c["ok"]
        elif self._state == "failed":
            glyph, color = "✗", c["fail"]

        self._state_label.setText(glyph)
        self._state_label.setStyleSheet(f"color: {color}; font-size: 11px;")
        self._desc_label.setStyleSheet(
            f"color: {color}; font-size: 12px; font-weight: {int(weight)};"
        )
        self.setStyleSheet(
            f"StepItemWidget {{ background-color: {bg}; border-radius: 5px; }}"
        )
        self._apply_elide()


class _DragHandle(QWidget):
    """可拖拽区域：按下拖动移动目标窗口。"""

    moved = Signal()

    def __init__(self, target: QWidget, parent=None):
        super().__init__(parent)
        self._target = target
        self._offset = None
        self._press_pos = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._offset = self._press_pos - self._target.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self._target.move(event.globalPosition().toPoint() - self._offset)
            self.moved.emit()
            event.accept()

    def mouseReleaseEvent(self, event):
        self._offset = None
        self._press_pos = None
        event.accept()

    def click_without_drag(self, event, tolerance: int = 4) -> bool:
        """判断本次释放是否为「点击」（未发生明显拖动）。"""
        if self._press_pos is None:
            return True
        return (event.globalPosition().toPoint() - self._press_pos).manhattanLength() <= tolerance


# ---------------------------------------------------------------------------
# 主面板
# ---------------------------------------------------------------------------


class ReplayStepPanel(QWidget):
    """回放步骤进度面板。"""

    stop_requested = Signal()
    pause_requested = Signal(bool)  # True=暂停, False=继续

    MODES = ("full", "mini", "hidden")

    def __init__(self, parent=None, mode: str = "full"):
        super().__init__(parent)
        self._steps: List[Dict] = []
        self._step_widgets: List[StepItemWidget] = []
        self._current_index = -1
        self._is_paused = False
        self._mode = mode if mode in self.MODES else "full"

        self._setup_window_flags()
        self._setup_ui()
        self._apply_theme()

    # ---------------- 窗口 ----------------

    def _setup_window_flags(self):
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFont(_ui_font())

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN, SHADOW_MARGIN)
        root.setSpacing(0)

        self._card = self._build_card()
        root.addWidget(self._card)

        self._pill = self._build_pill()
        root.addWidget(self._pill)

        self._apply_mode()

    def _add_shadow(self, widget: QWidget):
        effect = QGraphicsDropShadowEffect(widget)
        effect.setBlurRadius(26)
        effect.setOffset(0, 6)
        effect.setColor(QColor(0, 0, 0, 140 if isDarkTheme() else 60))
        widget.setGraphicsEffect(effect)

    def _build_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("ReplayCard")
        card.setFixedWidth(CARD_WIDTH)

        outer = QVBoxLayout(card)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- 标题栏（可拖拽）----
        header = _DragHandle(self, card)
        header.setFixedHeight(38)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(12, 0, 8, 0)
        header_layout.setSpacing(6)

        self._dot = QLabel()
        self._dot.setFixedSize(7, 7)
        header_layout.addWidget(self._dot)

        self._title_label = QLabel("回放进度")
        header_layout.addWidget(self._title_label)
        header_layout.addStretch()

        self._collapse_btn = self._icon_button("–", "收起为迷你面板")
        self._collapse_btn.clicked.connect(lambda: self.set_mode("mini"))
        header_layout.addWidget(self._collapse_btn)

        self._close_btn = self._icon_button("×", "隐藏面板（不中断回放）")
        self._close_btn.clicked.connect(self.hide_panel)
        header_layout.addWidget(self._close_btn)

        outer.addWidget(header)
        self._header = header

        # ---- 内容区 ----
        body = QWidget()
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(12, 2, 12, 12)
        body_layout.setSpacing(8)

        info = QHBoxLayout()
        info.setSpacing(8)
        self._progress_label = QLabel("步骤 0/0")
        info.addWidget(self._progress_label)
        info.addStretch()
        self._scenario_label = QLabel("")
        self._scenario_label.setMinimumWidth(0)
        self._scenario_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        info.addWidget(self._scenario_label, 1)
        body_layout.addLayout(info)

        self._progress_bar = _ProgressLine()
        body_layout.addWidget(self._progress_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumHeight(0)
        scroll.setMaximumHeight(232)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }"
                             "QScrollArea > QWidget > QWidget { background: transparent; }")

        self._steps_container = QWidget()
        self._steps_layout = QVBoxLayout(self._steps_container)
        self._steps_layout.setContentsMargins(0, 0, 0, 0)
        self._steps_layout.setSpacing(1)
        self._steps_layout.addStretch()

        scroll.setWidget(self._steps_container)
        self._scroll = scroll
        body_layout.addWidget(scroll, 1)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self._pause_btn = self._text_button("暂停")
        self._pause_btn.clicked.connect(self._on_pause_clicked)
        btns.addWidget(self._pause_btn, 1)

        self._stop_btn = self._text_button("停止")
        self._stop_btn.clicked.connect(self._on_stop_clicked)
        btns.addWidget(self._stop_btn, 1)
        body_layout.addLayout(btns)

        outer.addWidget(body)
        self._add_shadow(card)
        return card

    def _build_pill(self) -> QWidget:
        pill = _DragHandle(self)
        pill.setObjectName("ReplayPill")
        layout = QHBoxLayout(pill)
        layout.setContentsMargins(11, 0, 11, 0)
        layout.setSpacing(7)

        self._pill_dot = QLabel()
        self._pill_dot.setFixedSize(7, 7)
        layout.addWidget(self._pill_dot)

        self._pill_label = QLabel("回放 0/0")
        layout.addWidget(self._pill_label)

        self._pill_arrow = QLabel("⌃")
        layout.addWidget(self._pill_arrow)

        pill.setFixedHeight(30)
        pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_shadow(pill)

        def _on_release(event, _pill=pill):
            if _pill.click_without_drag(event):
                self.set_mode("full")
            _DragHandle.mouseReleaseEvent(_pill, event)

        pill.mouseReleaseEvent = _on_release
        return pill

    def _icon_button(self, text: str, tooltip: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setToolTip(tooltip)
        btn.setFixedSize(22, 22)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setObjectName("ReplayIconBtn")
        return btn

    def _text_button(self, text: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setFixedHeight(26)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setObjectName("ReplayTextBtn")
        return btn

    # ---------------- 主题 ----------------

    def _apply_theme(self):
        c = _palette()
        self._title_label.setStyleSheet(
            f"color: {c['title']}; font-size: 13px; font-weight: 600;"
        )
        self._dot.setStyleSheet(
            f"background-color: {c['accent']}; border-radius: 3px;"
        )
        self._pill_dot.setStyleSheet(
            f"background-color: {c['accent']}; border-radius: 3px;"
        )
        self._card.setStyleSheet(
            f"QFrame#ReplayCard {{ background-color: {c['card']};"
            f" border: 1px solid {c['border']}; border-radius: 12px; }}"
        )
        self._pill.setStyleSheet(
            f"QWidget#ReplayPill {{ background-color: {c['card']};"
            f" border: 1px solid {c['border']}; border-radius: 15px; }}"
        )
        self._progress_label.setStyleSheet(
            f"color: {c['sub']}; font-size: 11px;"
        )
        self._scenario_label.setStyleSheet(
            f"color: {c['sub']}; font-size: 11px;"
        )
        self._pill_label.setStyleSheet(
            f"color: {c['title']}; font-size: 12px; font-weight: 600;"
        )
        self._pill_arrow.setStyleSheet(f"color: {c['sub']}; font-size: 11px;")
        btn_style = (
            f"QPushButton#ReplayIconBtn {{ background: transparent; border: none;"
            f" color: {c['sub']}; font-size: 15px; border-radius: 5px; }}"
            f"QPushButton#ReplayIconBtn:hover {{ background-color: {c['btn_hover']};"
            f" color: {c['title']}; }}"
        )
        self._collapse_btn.setStyleSheet(btn_style)
        self._close_btn.setStyleSheet(btn_style)
        text_btn_style = (
            f"QPushButton#ReplayTextBtn {{ background-color: {c['btn']};"
            f" border: none; border-radius: 6px; color: {c['text']}; font-size: 12px; }}"
            f"QPushButton#ReplayTextBtn:hover {{ background-color: {c['btn_hover']};"
            f" color: {c['title']}; }}"
        )
        self._pause_btn.setStyleSheet(text_btn_style)
        self._stop_btn.setStyleSheet(text_btn_style)
        self._progress_bar.update()
        for item in self._step_widgets:
            item._update_style()

    # ---------------- 形态 ----------------

    def set_mode(self, mode: str):
        """切换面板形态: full / mini / hidden。"""
        if mode not in self.MODES:
            mode = "full"
        self._mode = mode
        self._apply_mode()

    def mode(self) -> str:
        return self._mode

    def _apply_mode(self):
        full = self._mode == "full"
        mini = self._mode == "mini"
        self._card.setVisible(full)
        self._pill.setVisible(mini)
        if self._mode == "hidden":
            self.hide()
            return
        self.adjustSize()
        if self.isVisible():
            self.show()

    # ---------------- 数据 ----------------

    def set_steps(self, steps: List[Dict], scenario_name: str = ""):
        """设置步骤列表"""
        self._steps = steps or []
        self._current_index = -1
        self._set_scenario_text(scenario_name)

        for w in self._step_widgets:
            self._steps_layout.removeWidget(w)
            w.deleteLater()
        self._step_widgets.clear()

        for i, step in enumerate(self._steps):
            action = step.get("action", "")
            desc = step.get("description", "") or action
            item = StepItemWidget(i, action, desc)
            self._steps_layout.insertWidget(i, item)
            self._step_widgets.append(item)

        self._update_progress()
        self.adjustSize()

    def _set_scenario_text(self, name: str):
        name = name or ""
        self._scenario_full = name
        metrics = QFontMetrics(self._scenario_label.font())
        self._scenario_label.setText(
            metrics.elidedText(name, Qt.TextElideMode.ElideRight, 120)
        )
        self._scenario_label.setToolTip(name)

    def set_current_step(self, index: int):
        """设置当前执行步骤"""
        self._current_index = index
        if 0 <= index < len(self._step_widgets):
            self._step_widgets[index].set_state("running")
            self._scroll.ensureWidgetVisible(self._step_widgets[index])
        self._update_progress()

    def set_step_completed(self, index: int, success: bool = True):
        """标记步骤完成"""
        if 0 <= index < len(self._step_widgets):
            self._step_widgets[index].set_state("completed" if success else "failed")
        self._update_progress()

    def _update_progress(self):
        total = len(self._steps)
        current = self._current_index + 1 if self._current_index >= 0 else 0
        percent = int(current / total * 100) if total else 0
        self._progress_label.setText(f"步骤 {current}/{total}")
        self._progress_bar.set_value(percent)
        self._pill_label.setText(f"回放 {current}/{total}")

    def _on_pause_clicked(self):
        self._is_paused = not self._is_paused
        self._pause_btn.setText("继续" if self._is_paused else "暂停")
        self.pause_requested.emit(self._is_paused)

    def _on_stop_clicked(self):
        self.stop_requested.emit()
        self.hide()

    # ---------------- 显示 ----------------

    def show_panel(self, x: int = 100, y: int = 100, mode: Optional[str] = None):
        """在指定位置显示面板（x/y 为卡片左上角，含投影偏移补偿）。"""
        if mode:
            self.set_mode(mode)
        if self._mode == "hidden":
            self.hide()
            return
        self.adjustSize()
        self.move(int(x) - SHADOW_MARGIN, int(y) - SHADOW_MARGIN)
        self.show()
        self.raise_()

    # 锚点名称 -> 参考窗口的哪个角
    ANCHORS = ("top-left", "top-right", "bottom-left", "bottom-right")

    def show_at_corner(self, anchor: str = "bottom-left", margin: int = 24,
                       mode: Optional[str] = None):
        """按锚点贴到参照窗口（默认主窗口）的某个角显示。"""
        if mode:
            self.set_mode(mode)
        if self._mode == "hidden":
            self.hide()
            return
        self.adjustSize()
        card_x, card_y = self._corner_position(anchor, margin)
        self.move(card_x - SHADOW_MARGIN, card_y - SHADOW_MARGIN)
        self.show()
        self.raise_()

    def reposition(self):
        """已显示时按当前锚点重新摆放（步骤数量变化后高度会变）。"""
        if not self.isVisible() or self._mode == "hidden":
            return
        self.adjustSize()
        card_x, card_y = self._corner_position(self._anchor, self._anchor_margin)
        self.move(card_x - SHADOW_MARGIN, card_y - SHADOW_MARGIN)

    def _reference_rect(self):
        parent = self.parentWidget()
        if parent is not None:
            win = parent.window()
            if win is not None and win.isVisible():
                geo = win.frameGeometry()
                return geo.x(), geo.y(), geo.width(), geo.height()
            geo = parent.frameGeometry()
            return geo.x(), geo.y(), geo.width(), geo.height()
        screen = self.screen()
        if screen is not None:
            geo = screen.availableGeometry()
            return geo.x(), geo.y(), geo.width(), geo.height()
        return 0, 0, 1920, 1080

    def _corner_position(self, anchor: str, margin: int):
        if anchor not in self.ANCHORS:
            anchor = "bottom-left"
        self._anchor = anchor
        self._anchor_margin = margin
        rx, ry, rw, rh = self._reference_rect()
        card_w = self.width() - 2 * SHADOW_MARGIN
        card_h = self.height() - 2 * SHADOW_MARGIN
        if anchor.endswith("right"):
            card_x = rx + rw - margin - card_w
        else:
            card_x = rx + margin
        if anchor.startswith("bottom"):
            card_y = ry + rh - margin - card_h
        else:
            card_y = ry + margin
        return card_x, card_y

    def hide_panel(self):
        """隐藏面板（不中断回放）"""
        self.hide()
