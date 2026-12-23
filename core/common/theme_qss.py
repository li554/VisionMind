# SPDX-License-Identifier: MIT
"""主题样式生成层：QWidget 侧所有主题颜色的唯一出口。

为什么需要它
------------
改造前颜色有三个来源：全局 QSS（两份手写文件）、QPalette、以及各控件在
``__init__`` 里拼出来的控件级 setStyleSheet。三源互不同步，于是出现
「浅色输入框 + 深色弹出列表」「切主题后控件不重算」这类问题，而且每加一个
控件就得记得手动接一次主题。

现在只保留一个真源：``core/qml_support/theme.py`` 的 ``ThemeBridge.LIGHT/DARK``
（QML 页拿到的 ``Tokens`` 就是它）。本模块负责两件事：

1. 把色板派生成控件语义键（``fieldBg`` / ``popupBg`` / ``selectionBg`` ...），
   业务代码只认这些键，不认识具体 hex；
2. 用模板渲染「基础控件层」QSS。``main_window.load_qss()`` 调 ``compose()``
   把业务层和基础层拼在一起交给 ``QApplication.setStyleSheet()``，切换主题
   只需要重设一次样式表，所有控件自动跟着变。

拼接顺序
--------
业务层在前、基础层在后。基础层只用类型 / 属性选择器（特异性低），所以它能
覆盖历史上写死在 ``light_theme.qss`` 里的输入控件规则，却压不住业务用
``#id`` / ``.Class`` 定义的界面专有规则——那些仍然优先。
"""

import os
from string import Template

# 业务层 QSS 文件名，与 Config.QSS_DIR 配合使用
_QSS_FILES = {'light': 'light_theme.qss', 'dark': 'dark_theme.qss'}


def _is_dark(theme=None):
    """判断目标主题。传了 theme 就用传进来的，否则问 ThemeManager。"""
    if theme is None:
        try:
            from core.common.theme_manager import theme_manager
            return bool(theme_manager.is_dark_theme())
        except Exception:  # noqa: BLE001 - 初始化早期取不到时按亮色处理
            return False
    return str(theme).lower().endswith('dark')


def tokens(theme=None):
    """返回当前主题的完整色板（真源色 + 控件语义派生色）。

    派生键只增不改：``palette()`` / ``color(key)`` 仍然能拿到原有键。
    """
    from core.qml_support.theme import ThemeBridge

    dark = _is_dark(theme)
    colors = dict(ThemeBridge.DARK if dark else ThemeBridge.LIGHT)
    colors.update({
        # 输入类：亮色下输入框比卡片略白，暗色下比卡片略亮，形成层次
        'fieldBg': '#2d2d2d' if dark else '#ffffff',
        'fieldBorder': '#3a3a3a' if dark else '#d1d1d6',
        'fieldText': colors['text'],
        'placeholder': colors['faint'],
        # 弹出层
        'popupBg': '#2b2b2b' if dark else '#ffffff',
        'popupBorder': colors['border'],
        # 选中态 / 焦点框
        'selectionBg': colors['brand'],
        'selectionText': '#ffffff',
        'focusRing': colors['brand'],
        # 悬浮
        'hoverBg': colors['cardHover'],
        'hoverBorder': colors['brandLine'],
        # 禁用
        'disabledText': colors['faint'],
        'disabledBg': '#2a2a2a' if dark else '#f2f2f7',
        # 按钮悬浮时的品牌色（比主色略深/略亮）
        'brandHover': '#6a9bff' if dark else '#1d4ed8',
        # 提示气泡用深底白字，两套主题都保证可读
        'tooltipBg': '#333333' if dark else '#1c1c1c',
        'tooltipText': '#ffffff',
        # 开关旋钮：深色主题下用浅色圆点，亮色主题下用纯白
        'knobBg': '#f0f0f0' if dark else '#ffffff',
    })
    colors['chevron'] = _chevron_url(dark)
    return colors


def _resource_root():
    try:
        from core.common.config import Config
        return Config.RESOURCE_DIR
    except Exception:  # noqa: BLE001 - 极端情况下退回到包相对路径
        return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))), 'resources')


def _chevron_url(dark):
    """下拉框箭头的 QSS url()。QSS 的相对路径按进程工作目录解析，不可靠，
    这里统一拼绝对路径并转成正斜杠（Windows 上 url() 也认正斜杠）。"""
    svg = 'chevron_down_dark.svg' if dark else 'chevron_down_light.svg'
    path = os.path.join(_resource_root(), 'icons', 'svg', svg)
    return path.replace('\\', '/')


_BASE_TEMPLATE = Template("""
/* ======================================================================
   基础控件层：由 core/common/theme_qss.py 从 Tokens 生成，勿手改。
   业务 rules 在上面，这里只用低特异性选择器补「历史上没人管」的控件。
   ====================================================================== */

/* 基础前景色：所有未显式设色的控件都从这里继承主题文字色 */
QWidget { color: $text; }
QLabel { background: transparent; }

/* ---------- 输入类 ---------- */
QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
    background-color: $fieldBg;
    border: 1px solid $fieldBorder;
    border-radius: 8px;
    padding: 4px 8px;
    color: $fieldText;
    selection-background-color: $selectionBg;
    selection-color: $selectionText;
}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid $focusRing;
}
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled,
QSpinBox:disabled, QDoubleSpinBox:disabled {
    color: $disabledText;
    background-color: $disabledBg;
}

/* 数字框：去掉原生上下箭头（Windows 11 style 下会画出老式箭头，很丑）。
   数值仍可键盘输入 / 上下键调整；滚轮改值已被 main.py 的 _WheelBlocker 全局禁用。*/
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {
    width: 0px;
    height: 0px;
    border: none;
    background: transparent;
}
QSpinBox::up-arrow, QSpinBox::down-arrow,
QDoubleSpinBox::up-arrow, QDoubleSpinBox::down-arrow {
    width: 0px;
    height: 0px;
    image: none;
}

/* ---------- 下拉框 ---------- */
QComboBox {
    background-color: $fieldBg;
    border: 1px solid $fieldBorder;
    border-radius: 8px;
    padding: 4px 26px 4px 8px;
    color: $fieldText;
}
QComboBox:hover { border: 1px solid $hoverBorder; }
QComboBox:focus, QComboBox:on { border: 1px solid $focusRing; }
QComboBox:disabled { color: $disabledText; background-color: $disabledBg; }
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 22px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: url("$chevron");
    width: 12px;
    height: 12px;
}
/* 弹出列表是独立顶层控件，不写这条就会整段吃 QPalette（深色下是黑底） */
QComboBox QAbstractItemView {
    background-color: $popupBg;
    border: 1px solid $popupBorder;
    border-radius: 6px;
    padding: 4px;
    color: $fieldText;
    outline: 0;
    selection-background-color: $selectionBg;
    selection-color: $selectionText;
}
QComboBox QAbstractItemView::item {
    min-height: 26px;
    padding: 2px 8px;
    border-radius: 4px;
}
QComboBox QAbstractItemView::item:hover {
    background-color: $hoverBg;
    color: $text;
}
QComboBox QAbstractItemView::item:selected {
    background-color: $selectionBg;
    color: $selectionText;
}

/* ---------- 勾选 / 单选 ---------- */
QCheckBox::indicator, QRadioButton::indicator {
    width: 15px;
    height: 15px;
    border: 1px solid $fieldBorder;
    background-color: $fieldBg;
}
QCheckBox::indicator { border-radius: 4px; }
QRadioButton::indicator { border-radius: 8px; }
QCheckBox::indicator:hover, QRadioButton::indicator:hover {
    border: 1px solid $brand;
}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {
    background-color: $brand;
    border: 1px solid $brand;
}
QCheckBox::indicator:checked:disabled, QRadioButton::indicator:checked:disabled {
    background-color: $disabledText;
    border: 1px solid $disabledText;
}

/* ---------- 列表 / 树 / 表 ---------- */
QListView, QListWidget, QTreeView, QTableView {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 8px;
    outline: 0;
    alternate-background-color: $bg;
    selection-background-color: $selectionBg;
    selection-color: $selectionText;
}
QListView::item, QListWidget::item, QTreeView::item {
    min-height: 24px;
    padding: 2px 6px;
}
QListView::item:hover, QListWidget::item:hover, QTreeView::item:hover {
    background-color: $hoverBg;
}
QListView::item:selected, QListWidget::item:selected, QTreeView::item:selected {
    background-color: $selectionBg;
    color: $selectionText;
}
QHeaderView::section {
    background-color: $bg;
    color: $sub;
    border: none;
    border-bottom: 1px solid $border;
    padding: 4px 8px;
}
QTableCornerButton::section { background-color: $bg; border: none; }

/* ---------- 提示气泡 ---------- */
QToolTip {
    background-color: $tooltipBg;
    color: $tooltipText;
    border: 1px solid $tooltipBg;
    border-radius: 6px;
    padding: 4px 8px;
}

/* ---------- 按钮变体（compat 控件靠动态属性选中这几条） ---------- */
QPushButton[variant="primary"] {
    background-color: $brand;
    color: $selectionText;
    border: none;
    border-radius: 8px;
    padding: 6px 18px;
    font-size: 13px;
}
QPushButton[variant="primary"]:hover { background-color: $brandHover; }
QPushButton[variant="primary"]:pressed { background-color: $brandHover; }
QPushButton[variant="primary"]:disabled {
    background-color: $disabledBg;
    color: $disabledText;
}
QPushButton[variant="secondary"] {
    background-color: $fieldBg;
    color: $text;
    border: 1px solid $fieldBorder;
    border-radius: 8px;
    padding: 6px 18px;
    font-size: 13px;
}
QPushButton[variant="secondary"]:hover {
    background-color: $hoverBg;
    border: 1px solid $brand;
}
QPushButton[variant="secondary"]:disabled {
    color: $disabledText;
    border: 1px solid $fieldBorder;
}
QPushButton[variant="tool"], QToolButton[variant="tool"] {
    background: transparent;
    border: none;
    border-radius: 4px;
}
QPushButton[variant="tool"]:hover, QToolButton[variant="tool"]:hover {
    background-color: $hoverBg;
}

/* ---------- 文本角色（替代逐控件写 font-size / color） ---------- */
QLabel[role="title"] { font-size: 20px; font-weight: 600; }
QLabel[role="subtitle"] { font-size: 16px; font-weight: 600; }
QLabel[role="strong"] { font-size: 14px; font-weight: 600; }
QLabel[role="body"] { font-size: 13px; }
QLabel[role="caption"] { color: $faint; font-size: 12px; }
QLabel[role="hint"] { color: $sub; font-size: 12px; }
QLabel[role="error"] { color: $err; font-size: 12px; }

/* 状态色：控件按语义打 state 属性，切主题自动跟随 */
QWidget[state="ok"] { color: $ok; }
QWidget[state="warn"] { color: $warn; }
QWidget[state="err"] { color: $err; }
QWidget[state="muted"] { color: $faint; }

/* ---------- 原生消息框（异常上报用，不依赖任何业务样式） ---------- */
QMessageBox { background-color: $card; }
QMessageBox QLabel { color: $text; }
QMessageBox QPushButton {
    background-color: $fieldBg;
    color: $text;
    border: 1px solid $fieldBorder;
    border-radius: 8px;
    padding: 5px 16px;
    min-width: 64px;
}
QMessageBox QPushButton:hover { background-color: $hoverBg; border-color: $brand; }

/* ---------- Toast 浮层 ---------- */
#Toast { background-color: $card; border: 1px solid $border; border-radius: 8px; }
#ToastTitle { color: $text; font-weight: 600; }
#ToastContent { color: $sub; }
#Toast[level="success"] { border-left: 3px solid $ok; }
#Toast[level="warning"] { border-left: 3px solid $warn; }
#Toast[level="error"] { border-left: 3px solid $err; }
#Toast[level="info"] { border-left: 3px solid $brand; }
""")


def base_qss(theme=None):
    """渲染基础控件层（不含业务界面规则）。"""
    return _BASE_TEMPLATE.substitute(tokens(theme))


def business_qss(theme=None):
    """读取手写的业务界面层；文件缺失时返回空串（不影响基础层生效）。"""
    name = _QSS_FILES['dark' if _is_dark(theme) else 'light']
    path = os.path.join(_resource_root(), 'qss', name)
    try:
        with open(path, 'r', encoding='utf-8') as handle:
            return handle.read()
    except OSError as exc:
        print('[theme_qss] 读取业务样式失败: %s (%s)' % (path, exc))
        return ''


def compose(theme=None):
    """业务层 + 基础层，交给 QApplication.setStyleSheet()。"""
    return business_qss(theme) + '\n' + base_qss(theme)
