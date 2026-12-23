# SPDX-License-Identifier: MIT
"""qfluentwidgets 控件的原生替身。

项目已彻底去掉 qfluentwidgets 依赖，但大量业务代码仍在用旧控件名
（`PushButton("取消")`、`CaptionLabel("说明")`、`InfoBar.success(...)`）。
本模块用 Qt 原生控件 + 项目主题色提供同名类，让这些调用点不必逐个改写：

- 控件：PrimaryPushButton / PushButton / TransparentToolButton / SubtitleLabel /
  CaptionLabel / BodyLabel / LineEdit / ListWidget / CheckBox / ComboBox / IconWidget
- 提示条：InfoBar（转成 core.common.widgets.toast，不创建控件）
- 对话框基类：MessageBox（标题 + 正文 + 按钮行）、MessageBoxBase（自定义内容 + 校验）

按钮构造兼容 qfw 的两种写法：`PushButton("文字", parent)` 与
`PushButton(图标, " 文字", parent)`；图标对象只要有 `icon()` 即可（AppIcon、_IconProxy 都行）。
"""

from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QCheckBox, QComboBox, QDoubleSpinBox, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QMenu, QPlainTextEdit,
    QProgressBar, QPushButton, QRadioButton, QScrollArea, QSlider, QSpinBox,
    QToolButton, QVBoxLayout, QWidget)

from .base import BaseDialog
from .themed import apply_role, apply_variant, install_theme_style


def _as_qicon(value):
    """把 AppIcon / _IconProxy / QIcon 统一成 QIcon；认不出给空图标。"""
    if value is None:
        return None
    if isinstance(value, QIcon):
        return value
    fn = getattr(value, "icon", None)
    if callable(fn):
        try:
            icon = fn()
            if isinstance(icon, QIcon):
                return icon
        except Exception:  # noqa: BLE001
            return None
    return None


def _split_button_args(args, kwargs):
    """解析 (文字[, parent]) / (图标, 文字[, parent]) 两种按钮构造。"""
    text = kwargs.get("text", "")
    icon = kwargs.get("icon")
    parent = kwargs.get("parent")
    rest = list(args)
    if rest:
        first = rest.pop(0)
        if isinstance(first, str):
            text = first
        else:
            icon = first
    if rest:
        second = rest.pop(0)
        if isinstance(second, str):
            text = second
        else:
            parent = second
    if rest:
        parent = rest.pop(0)
    return text, icon, parent


class PrimaryPushButton(QPushButton):
    """主按钮：品牌色实心。颜色由 theme_qss 的 [variant="primary"] 给出。"""

    def __init__(self, *args, **kwargs):
        text, icon, parent = _split_button_args(args, kwargs)
        super().__init__(text, parent)
        qicon = _as_qicon(icon)
        if qicon is not None:
            self.setIcon(qicon)
        self.setCursor(self.cursor())
        apply_variant(self, "primary")


class PushButton(QPushButton):
    """次按钮：描边。颜色由 theme_qss 的 [variant="secondary"] 给出。"""

    def __init__(self, *args, **kwargs):
        text, icon, parent = _split_button_args(args, kwargs)
        super().__init__(text, parent)
        qicon = _as_qicon(icon)
        if qicon is not None:
            self.setIcon(qicon)
        apply_variant(self, "secondary")


class TransparentToolButton(QToolButton):
    """无边框工具按钮（图标按钮）。"""

    def __init__(self, icon=None, parent=None):
        super().__init__(parent)
        qicon = _as_qicon(icon)
        if qicon is not None:
            self.setIcon(qicon)
        self.setAutoRaise(True)
        apply_variant(self, "tool")


class SubtitleLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        apply_role(self, "subtitle")


class CaptionLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        apply_role(self, "caption")


class BodyLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        apply_role(self, "body")


class StrongBodyLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        apply_role(self, "strong")


class LineEdit(QLineEdit):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)


class ListWidget(QListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)


class CheckBox(QCheckBox):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)


class ComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)


class SpinBox(QSpinBox):
    """数字输入：隐藏原生上下按钮（Windows 11 style 下会画出老式箭头）。
    值仍可键盘输入或按上下键调整；滚轮改值已由 main.py 的 _WheelBlocker 全局禁用。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)


class DoubleSpinBox(QDoubleSpinBox):
    """同 SpinBox，浮点版本。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)


class Slider(QSlider):
    def __init__(self, orientation=None, parent=None):
        super().__init__(orientation if orientation is not None else Qt.Orientation.Horizontal, parent)


class PlainTextEdit(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)


class TextEdit(QPlainTextEdit):
    """qfw TextEdit 的替身（旧代码只用纯文本接口）。"""

    def __init__(self, parent=None):
        super().__init__(parent)


class ProgressBar(QProgressBar):
    def __init__(self, parent=None):
        super().__init__(parent)


class RadioButton(QRadioButton):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)


class TitleLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        apply_role(self, "title")


class SimpleCardWidget(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SimpleCardWidget")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)


def _qcolor(value, fallback=None) -> QColor:
    """把主题色值转成 QColor；认不出（空值、怪写法）就用主题文字色兜底。"""
    if isinstance(value, QColor):
        return QColor(value)
    text = str(value or "").strip()
    if text:
        col = QColor(text)
        if col.isValid():
            return col
    if fallback:
        return QColor(fallback)
    from .themed import current
    return QColor(current('text'))


class SwitchButton(QAbstractButton):
    """左右滑动开关。

    这个类名原本对应 qfw 的开关；本项目以前用 QCheckBox 顶替，画出来是一个带
    对勾的方框，跟卡片其它部分的视觉语言对不上。这里改自绘：track 是圆角胶囊、
    knob 是圆点，切换时用 150ms 缓动平移。

    qfw 的 API 面保留：checkedChanged(bool)、setOnText / setOffText、toggled、
    blockSignals、isChecked / setChecked 全部沿用 QAbstractButton 语义。
    """

    checkedChanged = Signal(bool)

    _TRACK_W = 44
    _TRACK_H = 22
    _ANIM_MS = 150

    def __init__(self, parent=None):
        super().__init__(parent)
        self._on_text = ""
        self._off_text = ""
        self._knob = 0.0
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(self._TRACK_W, self._TRACK_H)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(self._ANIM_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._on_anim_value)
        self._anim.finished.connect(self._on_anim_finished)
        self.toggled.connect(self._on_toggled)
        self._connect_theme()

    # --- qfw 兼容 API：文字不再绘制，但读写保留，调用点不必改 ---
    def setOnText(self, text):
        self._on_text = str(text or "")

    def setOffText(self, text):
        self._off_text = str(text or "")

    # --- 主题 ---
    def _connect_theme(self):
        """主题切换后重绘；拿不到管理器（纯逻辑测试）就跳过。"""
        try:
            from ..theme_manager import theme_manager
            theme_manager.theme_changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001
            pass

    def _on_theme_changed(self, *_args):
        self.update()

    # --- 动画 ---
    def _on_toggled(self, checked):
        self.checkedChanged.emit(bool(checked))
        target = 1.0 if checked else 0.0
        self._anim.stop()
        self._anim.setStartValue(float(self._knob))
        self._anim.setEndValue(target)
        self._anim.start()
        self.update()

    def _on_anim_value(self, value):
        try:
            self._knob = float(value)
        except (TypeError, ValueError):
            return
        self.update()

    def _on_anim_finished(self):
        self._knob = 1.0 if self.isChecked() else 0.0
        self.update()

    # --- 几何 ---
    def sizeHint(self):
        return QSize(self._TRACK_W, self._TRACK_H)

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        """整块都可点（默认只认内容矩形内）。"""
        return self.rect().contains(pos)

    # --- 绘制 ---
    def paintEvent(self, event):
        from .theme_colors import palette
        colors = palette() or {}
        enabled = self.isEnabled()
        checked = self.isChecked()
        w = float(self.width())
        h = float(self.height())
        radius = h / 2.0

        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

            if not enabled:
                track_color = _qcolor(colors.get("chip"))
                border_color = None
            elif checked:
                track_color = _qcolor(colors.get("brand"))
                border_color = None
            else:
                track_color = _qcolor(colors.get("cardHover"))
                border_color = _qcolor(colors.get("border"))

            track = QRectF(0.5, 0.5, w - 1.0, h - 1.0)
            painter.setBrush(QBrush(track_color))
            if border_color is None:
                painter.setPen(Qt.PenStyle.NoPen)
            else:
                painter.setPen(QPen(border_color, 1.0))
            painter.drawRoundedRect(track, radius - 0.5, radius - 0.5)

            knob_d = h - 6.0
            knob_x = 3.0 + (w - 6.0 - knob_d) * self._knob
            if enabled:
                knob_color = _qcolor(colors.get("knobBg"))
            else:
                knob_color = _qcolor(colors.get("faint"))
            painter.setBrush(QBrush(knob_color))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QRectF(knob_x, 3.0, knob_d, knob_d))

            # 焦点：画 1px 品牌色描边，不用原生虚线焦点框（那正是粗糙感的来源）
            if self.hasFocus():
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(_qcolor(colors.get("brand")), 1.0))
                painter.drawRoundedRect(track.adjusted(1.5, 1.5, -1.5, -1.5),
                                        radius - 2.0, radius - 2.0)
        finally:
            painter.end()


class ScrollArea(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)


class IconWidget(QLabel):
    """图标占位（旧代码只把它当 QLabel 用）。"""

    def __init__(self, icon=None, parent=None):
        super().__init__(parent)
        qicon = _as_qicon(icon)
        if qicon is not None:
            self.setPixmap(qicon.pixmap(16, 16))


class InfoBar:
    """提示条替身：统一走项目自带的 toast（不创建 InfoBar 控件）。"""

    @staticmethod
    def _show(kind, title, content="", parent=None, **_kwargs):
        target = parent if parent is not None else _kwargs.get("parent")
        try:
            from .toast import show as show_toast
            # qfw 的 InfoBar 支持 duration；这里必须透传，否则调用方的
            # duration=6000 会被 **kwargs 吞掉，toast 固定 2 秒就关。
            try:
                duration = int(_kwargs.get("duration", 2000))
            except (TypeError, ValueError):
                duration = 2000
            show_toast(target, str(title), str(content or ""), duration=duration,
                       level=kind)
        except Exception:  # noqa: BLE001
            print("[InfoBar] %s: %s %s" % (kind, title, content))

    @classmethod
    def success(cls, title, content="", parent=None, **kwargs):
        cls._show("success", title, content, parent, **kwargs)

    @classmethod
    def warning(cls, title, content="", parent=None, **kwargs):
        cls._show("warning", title, content, parent, **kwargs)

    @classmethod
    def error(cls, title, content="", parent=None, **kwargs):
        cls._show("error", title, content, parent, **kwargs)

    @classmethod
    def info(cls, title, content="", parent=None, **kwargs):
        cls._show("info", title, content, parent, **kwargs)


class MessageBox(BaseDialog):
    """标题 + 正文 + 按钮行（对应 qfw MessageBox 的常用子集）。"""

    def __init__(self, title="", content="", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title or "提示")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        self.titleLabel = SubtitleLabel(title or "")
        self.contentLabel = QLabel(content or "")
        self.contentLabel.setWordWrap(True)
        layout.addWidget(self.titleLabel)
        layout.addWidget(self.contentLabel)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.addStretch(1)
        self.yesButton = PrimaryPushButton("确定")
        self.cancelButton = PushButton("取消")
        self.buttonLayout.addWidget(self.yesButton)
        self.buttonLayout.addWidget(self.cancelButton)
        layout.addLayout(self.buttonLayout)

        self.yesButton.clicked.connect(self.accept)
        self.cancelButton.clicked.connect(self.reject)


class MessageBoxBase(BaseDialog):
    """自定义内容 + 确定/取消（子类覆盖 validate() 决定是否放行）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.widget = QWidget(self)
        self.viewLayout = QVBoxLayout(self.widget)
        self.viewLayout.setContentsMargins(24, 20, 24, 12)
        self.viewLayout.setSpacing(12)
        outer.addWidget(self.widget, 1)

        self.buttonLayout = QHBoxLayout()
        self.buttonLayout.setContentsMargins(24, 0, 24, 20)
        self.buttonLayout.addStretch(1)
        self.yesButton = PrimaryPushButton("确定")
        self.cancelButton = PushButton("取消")
        self.buttonLayout.addWidget(self.yesButton)
        self.buttonLayout.addWidget(self.cancelButton)
        outer.addLayout(self.buttonLayout)

        self.yesButton.clicked.connect(self._on_yes)
        self.cancelButton.clicked.connect(self.reject)

    def validate(self) -> bool:
        return True

    def _on_yes(self):
        if self.validate():
            self.accept()


# ---- qfw FluentIcon / Action / RoundMenu 的原生替身（ui_state 与各插件共用）----

class _IconProxy:
    """图标代理：兼容 qfw FluentIcon 的两种用法。

    旧调用点既有 `Action(FIF.FOLDER, "文字")`（把图标对象交给 QAction），
    也有 `FIF.PHOTO.icon()`（自己取 QIcon）。AppIcon 里没有的名字返回空
    图标而不是 None —— 否则 `FIF.PHOTO.icon()` 会 AttributeError。
    """

    def __init__(self, app_icon=None):
        self._app_icon = app_icon

    def icon(self, theme=None, **_kwargs):
        try:
            if self._app_icon is not None:
                return self._app_icon.icon(theme)
        except Exception:  # noqa: BLE001
            pass
        return QIcon()

    def path(self, theme=None):
        try:
            if self._app_icon is not None:
                return self._app_icon.path(theme)
        except Exception:  # noqa: BLE001
            pass
        return ""

    def name(self):
        try:
            if self._app_icon is not None:
                return self._app_icon.name()
        except Exception:  # noqa: BLE001
            pass
        return ""


_MISSING_ICON_WARNED: set = set()


class _FIFMeta(type):
    """让 FIF.XXX 这种「类属性」也能按名字取图标。"""

    def __getattr__(cls, name):
        return cls._icon(name)


class FIF(metaclass=_FIFMeta):
    """qfw FluentIcon 的替身：只保留菜单/按钮用到的图标名，取值来自 AppIcon。"""

    _ALIASES = {
        "CLOSE": "CLOSE",
        "ADD": "ADD",
        "FOLDER": "FOLDER",
        "SAVE": "SAVE",
        "FOLDER_ADD": "FOLDER",
        "ADD_TO": "ADD",
        "LABEL": "LABEL",
        "SETTING": "SETTING",
        "EDIT": "EDIT",
        "DELETE": "DELETE",
        "SEARCH": "SEARCH",
        "PHOTO": "IMAGE",
        "TAG": "TAG",
        # 菜单语义名 → 实际 SVG：能复用的复用，避免为「取消/清空」再画一套。
        "ACCEPT": "TEST",
        "CANCEL": "CLOSE",
        "REMOVE": "CLEAR",
        "LEFT_ARROW": "UNDO",
        "RIGHT_ARROW": "REDO",
        "COPY": "COPY",
        "LIBRARY": "LIBRARY",
        "DICTIONARY": "DICTIONARY",
        "VIDEO": "VIDEO",
        "PLAY": "PLAY",
    }

    @classmethod
    def _icon(cls, name):
        try:
            from core.common.icons import AppIcon
            target = cls._ALIASES.get(name, name)
            app_icon = getattr(AppIcon, target, None)
            if app_icon is None and target not in _MISSING_ICON_WARNED:
                # 缺名过去是静默空图标，菜单里就会「有些有图标有些没有」；
                # 打一条告警方便以后补 SVG，但只打一次避免刷屏。
                _MISSING_ICON_WARNED.add(target)
                print('[FIF] 图标缺失：%s（AppIcon.%s 不存在）' % (name, target))
            return _IconProxy(app_icon)
        except Exception:  # noqa: BLE001
            return _IconProxy(None)


class Action(QAction):
    """qfw Action 的替身：按 (icon, text, parent) 构造原生 QAction。

    调用点形状是 Action(FIF.X, "文字") → action.triggered.connect(...) → menu.addAction(action)，
    QAction 已满足；图标既接受 AppIcon 实例（有 icon()）也接受现成的 QIcon。
    """

    def __init__(self, icon=None, text="", parent=None, checkable=False, checked=False, **_kwargs):
        super().__init__(str(text or ""), parent if isinstance(parent, QWidget) else None)
        if icon is not None:
            try:
                self.setIcon(icon.icon() if hasattr(icon, "icon") else icon)
            except Exception:  # noqa: BLE001
                pass
        if checkable:
            self.setCheckable(True)
            self.setChecked(bool(checked))


class RoundMenuCompat(QMenu):
    """qfw RoundMenu 的替身：右键菜单改用原生 QMenu，调用签名保持一致。

    菜单颜色由 themed 模板渲染，并在切换主题时自动重渲染：
    Windows 11 style 的菜单底色会跟随系统深色模式，而文字色来自应用
    调色板，两者不同步时就是「深色底 + 近黑字」。这里按当前主题色板
    显式指定背景、文字、选中、禁用与分隔线颜色。
    """

    _MENU_TEMPLATE = """
QMenu { background-color: $popupBg; border: 1px solid $popupBorder; border-radius: 6px; padding: 4px; }
QMenu::icon { width: 16px; height: 16px; }
QMenu::item { padding: 5px 26px 5px 8px; color: $text; border-radius: 4px; }
QMenu::item:selected { background-color: $hoverBg; color: $text; }
QMenu::item:disabled { color: $faint; }
QMenu::separator { height: 1px; background-color: $border; margin: 4px 8px; }
"""

    def __init__(self, title="", parent=None):
        super().__init__(str(title or ""), parent if isinstance(parent, QWidget) else None)
        self.setObjectName("RoundMenu")
        install_theme_style(self, self._MENU_TEMPLATE)

    def addAction(self, action, icon=None, triggered=None, checkable=False,
                  checked=False, enabled=True, **_kwargs):
        """兼容 qfw 的 addAction(文字, icon=..., triggered=...) 写法。"""
        from PySide6.QtGui import QAction
        if isinstance(action, QAction):
            # 菜单接管 action 的所有权：否则 QAction 只由 Python 侧局部变量持有，
            # 菜单析构时可能访问到已被回收的 action。
            if action.parent() is None:
                action.setParent(self)
            return super().addAction(action)
        act = QAction(str(action), self)
        if icon is not None:
            try:
                act.setIcon(icon)
            except Exception:  # noqa: BLE001
                pass
        if triggered is not None:
            act.triggered.connect(triggered)
        if checkable:
            act.setCheckable(True)
            act.setChecked(bool(checked))
        act.setEnabled(bool(enabled))
        super().addAction(act)
        return act

    def addSeparator(self):
        return super().addSeparator()

    # 不要在这里重写 exec：PySide6 6.11 下子类重写 QMenu.exec 再 super().exec(*args)
    # 透传，会在菜单弹出时直接访问冲突（0xC0000005，进程秒退）。qfw 的 exec(point)
    # 与 Qt 原生签名本来就一致，直接沿用父类实现即可。


# 页面里用的名字是 qfw 的 RoundMenu / Action，这里给出同名别名
RoundMenu = RoundMenuCompat

__all__ = [
    "BodyLabel", "CaptionLabel", "CheckBox", "ComboBox", "IconWidget", "InfoBar",
    "DoubleSpinBox", "LineEdit", "ListWidget", "MessageBox", "MessageBoxBase",
    "PlainTextEdit", "PrimaryPushButton", "ProgressBar", "PushButton", "RadioButton",
    "ScrollArea", "SimpleCardWidget", "Slider", "SpinBox", "StrongBodyLabel",
    "SubtitleLabel", "SwitchButton", "TextEdit", "TitleLabel",
    "TransparentToolButton",
]
