# SPDX-License-Identifier: MIT
"""主题化控件助手：让 QWidget 侧不再手写 hex，也不再各自订主题。

三种用法，按需选一种，不要同时用：

1. **语义属性**（首选，零代码跟随主题）::

       label = CaptionLabel("说明")
       apply_role(label, "caption")      # 颜色/字号由 theme_qss 的 [role=...] 给出
       apply_state(status_label, "ok")    # 动态状态用 [state=...]

2. **模板渲染**（控件需要一段自己的 QSS 时）::

       install_theme_style(self._hint, "QLabel { color: $faint; font-size: 12px; }")

   模板里的 ``$name`` 从 ``theme_qss.tokens()`` 取；切换主题时自动重渲染。

3. **混入类**（控件有较多自绘/多段样式）::

       class StatusChip(ThemedWidget, QWidget):
           _theme_template = "QLabel { color: $ok; }"

本模块只做"取色 + 重刷"，不定义色板；色板唯一真源是
``core/qml_support/theme.py`` 的 ThemeBridge.LIGHT/DARK。
"""

import weakref
from string import Template

from PySide6.QtWidgets import QWidget

# 与主题系统弱引用耦合：控件销毁后自动从重刷名单里消失，不会持有死引用
_STYLED = weakref.WeakSet()
_hook_installed = False


def render(template, extra=None):
    """用当前主题 tokens 渲染一段 QSS 模板（``$name`` 占位）。"""
    from core.common.theme_qss import tokens
    values = tokens()
    if extra:
        values.update(extra)
    return Template(template).substitute(values)


def current(role):
    """取当前主题的某个语义色，供自绘控件使用（未知角色回落到文字色）。"""
    from core.common.theme_qss import tokens
    data = tokens()
    return data.get(role, data['text'])


def refresh_widget(widget):
    """属性变化后让 QSS 重新匹配（Qt 不会自动重算属性选择器）。"""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def apply_role(widget, role):
    """给控件打语义角色（caption/hint/title/...），颜色字号交给全局 QSS。"""
    widget.setProperty('role', role)
    refresh_widget(widget)


def apply_state(widget, state):
    """给控件打状态色（ok/warn/err/muted）。"""
    widget.setProperty('state', state)
    refresh_widget(widget)


def clear_state(widget):
    widget.setProperty('state', '')
    refresh_widget(widget)


def apply_variant(widget, variant):
    """按钮变体：primary / secondary / tool（对应 theme_qss 的 [variant=...]）。"""
    widget.setProperty('variant', variant)
    refresh_widget(widget)


def _ensure_hook():
    global _hook_installed
    if _hook_installed:
        return
    try:
        from core.common.theme_manager import theme_manager
        theme_manager.theme_changed.connect(_rerender_all)
        _hook_installed = True
    except Exception as exc:  # noqa: BLE001 - 初始化早期没有主题管理器时不致命
        print('[themed] 无法接入主题切换: %s' % exc)


def _rerender_all(_theme=''):
    for widget in list(_STYLED):
        try:
            extra = getattr(widget, '_theme_extra', None)
            widget.setStyleSheet(render(widget._theme_template, extra))  # noqa: SLF001
        except Exception as exc:  # noqa: BLE001 - 单个控件异常不影响其它控件
            print('[themed] 重渲染失败: %s' % exc)


def install_theme_style(widget, template, extra=None):
    """给控件安装一段模板化样式，并登记到主题切换重渲染名单。"""
    widget._theme_template = template  # noqa: SLF001
    widget._theme_extra = extra  # noqa: SLF001
    widget.setStyleSheet(render(template, extra))
    _STYLED.add(widget)
    _ensure_hook()
    return widget


def themed_paint(painter, role, shape=None):
    """自绘控件用：按语义角色取色并填充（shape 由调用方决定）。"""
    from PySide6.QtGui import QColor
    painter.fillRect(shape or painter.viewport().rect(), QColor(current(role)))


class ThemedWidget:
    """混入类：控件自带 ``_theme_template``，实例化后自动安装并跟随主题。

    例::

        class Badge(ThemedWidget, QWidget):
            _theme_template = "QLabel { color: $ok; }"
            def __init__(self, parent=None):
                super().__init__(parent)
                self._install_theme()
    """

    _theme_template = ''

    def _install_theme(self):
        if self._theme_template:
            install_theme_style(self, self._theme_template, self._theme_context())

    def _theme_context(self):
        """子类可覆盖，往模板里补额外变量。"""
        return None
