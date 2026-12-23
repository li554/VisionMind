# SPDX-License-Identifier: MIT
"""
意图分析状态胶囊 — 嵌入标题栏菜单栏中央

- 作为普通 QWidget 嵌入主窗口标题栏中央，无浮动窗口
- 胶囊：状态点 + 当前意图文本，随 IntentAgent.analysis_updated 实时刷新
- 点击胶囊 → 展开/收起详情卡片（意图徽章 / 意图描述 / 建议列表 + 执行按钮）
- 卡片头部提供意图分析开关
"""

from PySide6.QtCore import QPointF, Qt, Signal, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QToolButton, QWidget,
)
from core.common.widgets.compat import SwitchButton

from core.common.theme_manager import theme_manager


class _Pill(QFrame):
    """可点击的胶囊（点击 = 固定/取消固定）"""

    clicked = Signal()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _PinDot(QWidget):
    """固定状态指示（替代 emoji 图钉）。

    未固定画空心圆环，已固定画实心圆 + 外环；尺寸随构造参数缩放，
    胶囊里用 14px 的那只只做指示（鼠标事件穿透给胶囊本身）。
    """

    clicked = Signal()

    def __init__(self, parent=None, size: int = 24):
        super().__init__(parent)
        self._active = False
        self._hover = False
        self._size = int(size)
        self.setFixedSize(self._size, self._size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_active(self, active: bool):
        self._active = bool(active)
        self.update()

    def is_active(self) -> bool:
        return self._active

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if (event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        from core.common.widgets.theme_colors import palette
        colors = palette() or {}
        brand = QColor(str(colors.get("brand") or "#2563eb"))
        sub = QColor(str(colors.get("sub") or "#4a4a4a"))
        edge = brand if (self._active or self._hover) else sub

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            cx = self.width() / 2.0
            cy = self.height() / 2.0
            unit = max(0.5, min(self.width(), self.height()) / 24.0)
            radius = 4.5 * unit
            if self._active:
                painter.setPen(QPen(brand, 1.4 * unit))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(cx, cy), radius + 3.0 * unit,
                                    radius + 3.0 * unit)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(brand))
                painter.drawEllipse(QPointF(cx, cy), radius, radius)
            else:
                painter.setPen(QPen(edge, 1.5 * unit))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(cx, cy), radius, radius)
        finally:
            painter.end()


class IntentSuggestionItem(QFrame):
    """详情卡片内的单条执行建议"""

    suggestion_clicked = Signal(str, dict)

    def __init__(self, title: str, message: str, action_name: str = "",
                 params: dict = None, parent=None):
        super().__init__(parent)
        self.setObjectName("IntentSugItem")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        self._title_label = QLabel(title)
        self._title_label.setObjectName("IntentSugTitle")
        self._title_label.setWordWrap(True)
        layout.addWidget(self._title_label)

        self._msg_label = QLabel(message)
        self._msg_label.setObjectName("IntentSugMsg")
        self._msg_label.setWordWrap(True)
        layout.addWidget(self._msg_label)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._action_label = QLabel(action_name or "")
        self._action_label.setObjectName("IntentSugTag")
        if not action_name:
            self._action_label.hide()
        row.addWidget(self._action_label)
        row.addStretch()
        self._exec_btn = QToolButton()
        self._exec_btn.setText("执行")
        self._exec_btn.setObjectName("IntentSugBtn")
        self._exec_btn.setFixedHeight(24)
        self._exec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._exec_btn.setToolTip("执行此建议")
        self._exec_btn.clicked.connect(
            lambda checked=False, a=action_name, p=params or {}:
            self.suggestion_clicked.emit(a, p)
        )
        row.addWidget(self._exec_btn)
        layout.addLayout(row)


class IntentFloatWidget(QFrame):
    """意图分析状态胶囊（嵌入菜单栏中间 + 下拉详情卡片）"""

    suggestion_clicked = Signal(str, dict)  # 点击执行建议
    enabled_toggled = Signal(bool)          # 开关切换
    geometry_changed = Signal()             # 尺寸变化（供外部重新定位卡片）

    CARD_WIDTH = 360

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IntentFloatWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._expanded = True  # 兼容旧 API
        self._pinned = False
        self._pill_state = "idle"
        self._pulse_on = False
        self._suggestion_items = []

        self._build_ui()
        self._reparent_card()
        self._apply_theme()
        theme_manager.theme_changed.connect(self._apply_theme)

    def _reparent_card(self):
        """将详情卡片挂载到主窗口作为普通子控件（非独立窗口）

        - 不设置独立窗口标志 / 窗口级透明：避免主窗口与卡片两个分层窗口在
          Windows 上叠加触发渲染异常（点击标题栏导致整个窗口消失且无法恢复）
        - 卡片随主窗口自动移动，仅需在胶囊水平位置变化时重新定位
        """
        main_win = self.window()
        if main_win and main_win is not self:
            self._card.setParent(main_win)
            self._card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            self._card.hide()
            # 卡片脱离胶囊子树后不再继承 QSS，需复制完整样式到卡片自身
            self._card.setStyleSheet(self.styleSheet())
            self.geometry_changed.connect(
                lambda: self._reposition_card() if self._card.isVisible() else None
            )

    # ----------------------- UI -----------------------

    def _build_ui(self):
        # 嵌入标题栏：布局紧凑贴合，无多余空白
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ---------- 状态胶囊 ----------
        self._pill = _Pill()
        self._pill.setObjectName("IntentPill")
        self._pill.setFixedHeight(30)
        self._pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pill.setToolTip("点击展开详情 · 再点收起")
        self._pill.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._pill.clicked.connect(self.toggle_expand)

        p = QHBoxLayout(self._pill)
        p.setContentsMargins(12, 0, 12, 0)
        p.setSpacing(8)

        self._pin_icon = _PinDot(self._pill, size=14)
        self._pin_icon.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._pin_icon.hide()
        p.addWidget(self._pin_icon)

        self._dot = QLabel("●")
        self._dot.setObjectName("IntentPillDot")
        self._dot.setFixedSize(10, 10)
        self._dot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        p.addWidget(self._dot)

        self._pill_text = QLabel("等待操作")
        self._pill_text.setObjectName("IntentPillText")
        p.addWidget(self._pill_text)
        root.addWidget(self._pill, 1)

        # ---------- 悬浮详情卡片 ----------
        self._card = QFrame()
        self._card.setObjectName("IntentCard")
        self._card.setFixedWidth(self.CARD_WIDTH)
        self._card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # 嵌入模式下卡片脱离子树挂到主窗口顶层；不添加 QGraphicsDropShadowEffect，
        # 避免在无边框透明主窗口上触发 Windows 渲染异常导致整个窗口消失
        self._card.hide()

        cv = QVBoxLayout(self._card)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)

        # 卡片头部
        header = QFrame()
        header.setObjectName("IntentCardHeader")
        header.setFixedHeight(52)
        h = QHBoxLayout(header)
        h.setContentsMargins(14, 0, 12, 0)
        h.setSpacing(8)

        # 与标题栏的「AI」按钮同一语言：文字徽标，不用 emoji
        self._card_icon = QLabel("AI")
        self._card_icon.setObjectName("IntentCardIcon")
        self._card_icon.setFixedSize(26, 26)
        self._card_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(self._card_icon)

        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        self._card_title = QLabel("意图分析")
        self._card_title.setObjectName("IntentCardTitle")
        title_box.addWidget(self._card_title)
        self._card_sub = QLabel("自动识别当前操作")
        self._card_sub.setObjectName("IntentCardSub")
        title_box.addWidget(self._card_sub)
        h.addLayout(title_box)
        h.addStretch()

        # 开关行：左侧文字标签 + 滑块 + 右侧「开/关」状态，光有勾选框看不出含义
        self._switch_label = QLabel("自动分析")
        self._switch_label.setObjectName("IntentSwitchLabel")
        h.addWidget(self._switch_label)

        self._switch = SwitchButton()
        self._switch.setOnText("")
        self._switch.setOffText("")
        self._switch.setChecked(True)
        self._switch.setToolTip("开启/关闭意图分析")
        self._switch.checkedChanged.connect(self._on_switch_changed)
        h.addWidget(self._switch)

        self._switch_state = QLabel("开")
        self._switch_state.setObjectName("IntentSwitchState")
        self._switch_state.setFixedWidth(14)
        self._switch_state.setProperty("on", True)
        h.addWidget(self._switch_state)

        self._pin_btn = _PinDot(size=24)
        self._pin_btn.setToolTip("固定/取消固定")
        self._pin_btn.clicked.connect(self.toggle_pin)
        h.addWidget(self._pin_btn)
        cv.addWidget(header)

        # 卡片主体
        body = QWidget()
        b = QVBoxLayout(body)
        b.setContentsMargins(12, 12, 12, 10)
        b.setSpacing(10)

        self._desc_label = QLabel("")
        self._desc_label.setObjectName("IntentCardDesc")
        self._desc_label.setWordWrap(True)
        b.addWidget(self._desc_label)

        self._section_label = QLabel("执行建议")
        self._section_label.setObjectName("IntentSectionLabel")
        b.addWidget(self._section_label)
        b.addWidget(self._hline())

        self._suggestions_box = QWidget()
        self._suggestions_layout = QVBoxLayout(self._suggestions_box)
        self._suggestions_layout.setContentsMargins(0, 0, 0, 0)
        self._suggestions_layout.setSpacing(8)

        self._empty_label = QLabel("暂无新建议\n继续操作，这里会出现可执行建议")
        self._empty_label.setObjectName("IntentEmptyHint")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setWordWrap(True)
        self._empty_label.hide()
        self._suggestions_layout.addWidget(self._empty_label)
        b.addWidget(self._suggestions_box)
        cv.addWidget(body, 1)

        # 卡片底部
        footer = QFrame()
        footer.setObjectName("IntentCardFooter")
        footer.setFixedHeight(32)
        f = QHBoxLayout(footer)
        f.setContentsMargins(12, 0, 12, 0)
        f.setSpacing(6)
        self._hint_label = QLabel("操作后将自动分析意图并给出建议")
        self._hint_label.setObjectName("IntentCardHint")
        f.addWidget(self._hint_label)
        cv.addWidget(footer)

        # 卡片独立于胶囊布局，由 _reparent_card 挂载到主窗口顶层

        # 分析中脉冲动画
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(500)
        self._pulse_timer.timeout.connect(self._on_pulse)

    @staticmethod
    def _repolish(widget):
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    @staticmethod
    def _hline() -> QFrame:
        """1px 分隔线：颜色由 QSS 的 #IntentSep 给，切主题自动跟随。"""
        line = QFrame()
        line.setObjectName("IntentSep")
        line.setFrameShape(QFrame.Shape.NoFrame)
        line.setFixedHeight(1)
        line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        return line

    # ----------------------- 卡片定位（嵌入模式） -----------------------

    def _reposition_card(self):
        """将详情卡片定位到胶囊正下方（菜单栏下缘）"""
        if not self._card.isVisible():
            return
        win = self.window()
        if not win:
            return
        bar = getattr(win, "_title_bar", None)
        # 标题栏下缘在窗口坐标系中的 y（考虑 1px 外层边距）
        if bar:
            bar_bottom = bar.mapTo(win, bar.rect().bottomLeft()).y() + 1
        else:
            bar_bottom = 40
        # 卡片为主窗口子控件，使用主窗口本地坐标
        pill_center = self._pill.mapTo(win, self._pill.rect().center())
        x = max(0, pill_center.x() - self._card.width() // 2)
        # 卡片加宽后可能顶出窗口右边，夹回来（左边已由 max(0, ...) 夹住）
        overflow = x + self._card.width() - win.width()
        if overflow > 0:
            x = max(0, x - overflow)
        self._card.setGeometry(x, bar_bottom, self._card.width(), self._card.height())
        self._card.raise_()

    # ----------------------- 事件 -----------------------

    def moveEvent(self, event):
        """胶囊在标题栏中位置变化时，通知外部重新定位卡片"""
        super().moveEvent(event)
        self._update_geometry()

    def _show_card(self):
        if self._card.isVisible():
            return
        # 卡片脱离布局管理，显示前按内容重新计算高度
        self._card.adjustSize()
        self._card.show()
        self._update_geometry()

    def _hide_card(self):
        if not self._card.isVisible():
            return
        self._card.hide()

    def toggle_pin(self):
        self._pinned = not self._pinned
        self._pin_icon.setVisible(self._pinned)
        self._pin_icon.set_active(self._pinned)
        self._pin_btn.set_active(self._pinned)
        self._pill.setProperty("pinned", self._pinned)
        self._repolish(self._pill)
        if self._pinned:
            self._show_card()
        else:
            self._hide_card()
        self._resize_to_fit()

    def _update_geometry(self):
        """通知外部更新卡片位置"""
        self.geometry_changed.emit()

    def _resize_to_fit(self):
        """胶囊内容变化后按内容调整宽度，并通知外部重新居中 / 定位卡片

        直接基于字体度量实时计算文本宽度，绕开 Qt 布局 sizeHint 缓存
        （setText 后需事件循环处理 LayoutRequest 才刷新，无法同步跟随）
        """
        fm = self._pill_text.fontMetrics()
        text_w = fm.horizontalAdvance(self._pill_text.text())
        m = self._pill.layout().contentsMargins()
        sp = self._pill.layout().spacing()
        pin_w = self._pin_icon.width() if self._pin_icon.isVisible() else 0
        w = (m.left() + m.right()
             + (sp + pin_w if pin_w else 0)
             + self._dot.width() + sp + text_w + 2)
        self.resize(w, self.height())
        self._update_geometry()
        bar = getattr(self.window(), "_title_bar", None)
        if bar is not None:
            recenter = getattr(bar, "recenter_intent", None)
            if recenter is not None:
                recenter()

    # ----------------------- 状态 -----------------------

    def _set_pill_state(self, state: str):
        self._pill_state = state
        if state == "analyzing":
            if not self._pulse_timer.isActive():
                self._pulse_timer.start()
        else:
            self._pulse_timer.stop()
            self._pulse_on = False
        self._dot.setProperty("state", state)
        self._dot.setProperty("pulse", self._pulse_on)
        self._repolish(self._dot)

    def _on_pulse(self):
        self._pulse_on = not self._pulse_on
        self._dot.setProperty("pulse", self._pulse_on)
        self._repolish(self._dot)

    def update_analysis(self, result):
        if not result or not self.is_enabled():
            return
        intent = result.get("intent", "其他操作")
        if intent == "idle":
            intent = "等待操作"
        elif intent == "unknown":
            intent = "未知"
        desc = result.get("intent_description", "")
        suggestions = result.get("suggestions") or []
        self._pill_text.setText(intent)
        self._desc_label.setText(desc)
        self._set_suggestions(suggestions)
        state = "active" if suggestions else "idle"
        self._set_pill_state(state)
        self._resize_to_fit()
        self._reposition_card()

    def set_enabled(self, enabled: bool):
        self._switch.blockSignals(True)
        self._switch.setChecked(enabled)
        self._switch.blockSignals(False)
        self._apply_enabled_state(enabled)

    def is_enabled(self) -> bool:
        return self._switch.isChecked()

    def _on_switch_changed(self, checked: bool):
        self._apply_enabled_state(checked)
        self.enabled_toggled.emit(checked)

    def _apply_enabled_state(self, enabled: bool):
        self._clear_suggestions()
        if enabled:
            self._pill_text.setText("等待操作")
            self._desc_label.setText("")
            self._hint_label.setText("操作后将自动分析意图并给出建议")
            self._section_label.setText("执行建议")
            self._set_pill_state("idle")
        else:
            self._pill_text.setText("意图分析已关闭")
            self._desc_label.setText("")
            self._hint_label.setText("意图分析已关闭，操作不再被分析")
            self._section_label.setText("执行建议")
            self._set_pill_state("off")
        # 开关旁的状态文字（开 / 关）：光看滑块位置不好判断当前是否生效
        state_label = getattr(self, "_switch_state", None)
        if state_label is not None:
            state_label.setText("开" if enabled else "关")
            state_label.setProperty("on", bool(enabled))
            self._repolish(state_label)
        self._resize_to_fit()
        self._reposition_card()

    def toggle_expand(self):
        """点击胶囊：展开详情卡片；再点收起。"""
        if self._card.isVisible():
            self._hide_card()
        else:
            self._show_card()

    # ----------------------- 建议 -----------------------

    def _set_suggestions(self, suggestions):
        self._clear_suggestions()
        for s in suggestions[:3]:
            item = IntentSuggestionItem(
                s.get("title", "建议"),
                s.get("message", ""),
                s.get("action", ""),
                s.get("params", {}),
            )
            item.suggestion_clicked.connect(self.suggestion_clicked)
            self._suggestions_layout.addWidget(item)
            self._suggestion_items.append(item)
        has_sug = bool(suggestions)
        self._empty_label.setVisible(not has_sug)
        self._hint_label.setText(
            "发现 %d 条建议，点击「执行」即可直接操作" % len(suggestions)
            if has_sug else "暂无新建议，继续操作试试"
        )

    def _clear_suggestions(self):
        for item in self._suggestion_items:
            self._suggestions_layout.removeWidget(item)
            item.deleteLater()
        self._suggestion_items.clear()

    # ----------------------- 主题 -----------------------

    def _apply_theme(self, *_args):
        """按当前主题渲染 QSS。

        原来是两套 178 行的重复字符串（_DARK_QSS / _LIGHT_QSS），色值全手写，
        跟 QML 侧的 Tokens 对不上。现在只留一个模板，渲染时把色板摊平填进去。
        """
        qss = self._QSS_TEMPLATE.format(**self._palette_vars())
        self.setStyleSheet(qss)
        # 卡片已脱离胶囊子树，需同步应用完整样式
        if hasattr(self, "_card") and self._card.parent() is not self:
            self._card.setStyleSheet(qss)

    def _palette_vars(self) -> dict:
        """把 theme_colors.palette() 摊平成 QSS 模板变量。

        每个键都用 .get 兜底：色板以后加键或改名时这里不会 KeyError，
        只会让那一项退回浅色默认值。
        """
        from core.common.widgets.theme_colors import palette
        colors = palette() or {}
        defaults = {
            "card": "#ffffff",
            "cardHover": "#fafafa",
            "border": "#e5e5e5",
            "lineSoft": "#eeeeee",
            "text": "#1c1c1c",
            "sub": "#4a4a4a",
            "faint": "#7a7a7a",
            "brand": "#2563eb",
            "brandSoft": "#eef2fb",
            "brandLine": "#c9d3e6",
            "chip": "#f0f0f0",
        }
        return {key: str(colors.get(key) or fallback)
                for key, fallback in defaults.items()}

    # QSS 模板：花括号双写，渲染后才是真正的 {...}
    _QSS_TEMPLATE = """
    #IntentFloatWidget {{
        background: transparent;
    }}
    #IntentPill {{
        background-color: {card};
        border: 1px solid {border};
        border-radius: 15px;
    }}
    #IntentPill:hover, #IntentPill[pinned="true"] {{
        border: 1px solid {brand};
    }}
    #IntentPillDot {{ color: {faint}; font-size: 7px; }}
    #IntentPillDot[state="active"] {{ color: {brand}; }}
    #IntentPillDot[state="off"] {{ color: {faint}; }}
    #IntentPillDot[state="analyzing"] {{ color: {brand}; }}
    #IntentPillDot[state="analyzing"][pulse="true"] {{ color: {brandLine}; }}
    #IntentPillText {{ color: {sub}; font-size: 12px; font-weight: 500; }}

    #IntentCard {{
        background-color: {card};
        border: 1px solid {border};
        border-radius: 12px;
    }}
    #IntentCardHeader {{
        background-color: transparent;
        border-bottom: 1px solid {lineSoft};
        border-top-left-radius: 12px;
        border-top-right-radius: 12px;
    }}
    #IntentCardIcon {{
        background-color: {brandSoft};
        border: 1px solid {brandLine};
        border-radius: 7px;
        color: {brand};
        font-size: 11px;
        font-weight: 700;
    }}
    #IntentCardTitle {{ color: {text}; font-size: 13px; font-weight: 600; }}
    #IntentCardSub {{ color: {faint}; font-size: 11px; }}
    #IntentSwitchLabel {{ color: {sub}; font-size: 11px; }}
    #IntentSwitchState {{ color: {faint}; font-size: 11px; }}
    #IntentSwitchState[on="true"] {{ color: {brand}; }}

    #IntentCardDesc {{ color: {sub}; font-size: 12px; }}
    #IntentSectionLabel {{ color: {faint}; font-size: 11px; font-weight: 600; }}
    #IntentSep {{ background-color: {lineSoft}; border: none; }}
    #IntentSugItem {{
        background-color: {cardHover};
        border: 1px solid {border};
        border-radius: 10px;
    }}
    #IntentSugTitle {{ color: {text}; font-size: 12px; font-weight: 600; }}
    #IntentSugMsg {{ color: {sub}; font-size: 11px; }}
    #IntentSugTag {{
        color: {faint};
        background-color: {chip};
        padding: 2px 8px;
        border-radius: 999px;
        font-size: 10px;
    }}
    #IntentSugBtn {{
        background-color: {brandSoft};
        color: {brand};
        border: 1px solid {brandLine};
        border-radius: 6px;
        padding: 0 10px;
        font-size: 11px;
    }}
    #IntentSugBtn:hover {{ background-color: {brandLine}; }}
    #IntentEmptyHint {{ color: {faint}; font-size: 12px; padding: 18px 12px; }}
    #IntentCardFooter {{
        background-color: transparent;
        border-top: 1px solid {lineSoft};
        border-bottom-left-radius: 12px;
        border-bottom-right-radius: 12px;
    }}
    #IntentCardHint {{ color: {faint}; font-size: 11px; }}
    """