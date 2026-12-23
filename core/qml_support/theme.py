# SPDX-License-Identifier: MIT
"""QML 色表桥：深浅两套语义色，跟随 ThemeManager 主题变化。

原来是 plugins/testing/interfaces/qml_bridge.py 里的 ThemeBridge，多个页面都要用，
抽到公共层；QML 侧以 context property 名 Tokens 注入（不叫 Theme，因为 import Shadcn
后 Theme 是库里的 singleton，同名会解析歧义）。
"""

from PySide6.QtCore import Property, QObject, Signal


class ThemeBridge(QObject):
    """QML 色表：深浅两套，跟随 ThemeManager 主题变化"""

    changed = Signal()

    # panel 是卡片底色，panel2 是卡片里的第二层（输入框、徽标、行 hover），
    # line 是常规描边，lineSoft 是更淡的分割线，brandLine 是选中态描边。
    # 色值刻意保持中性灰（r=g=b 或接近），只有品牌色带蓝：原版 qfluentwidgets
    # 的深色是 #202020 系的中性黑，早先这套偏蓝（#111417 / #191d22），叠在
    # QWidget 版旁边一眼就是两种风格。
    LIGHT = {
        'bg': '#f3f4f6', 'card': '#ffffff', 'cardHover': '#fafafa',
        'border': '#e5e5e5', 'borderStrong': '#d4d4d4', 'lineSoft': '#eeeeee',
        'text': '#1c1c1c', 'sub': '#4a4a4a', 'faint': '#7a7a7a',
        'brand': '#2563eb', 'brandSoft': '#eef2fb', 'brandLine': '#c9d3e6',
        'ok': '#15803d', 'okSoft': '#eef7f1',
        'warn': '#b45309', 'warnSoft': '#fbf5ec',
        'err': '#dc2626', 'errSoft': '#fceeee',
        'chip': '#f0f0f0', 'code': '#fafafa',
    }
    DARK = {
        'bg': '#1e1e1e', 'card': '#272727', 'cardHover': '#2d2d2d',
        'border': '#3a3a3a', 'borderStrong': '#4a4a4a', 'lineSoft': '#2f2f2f',
        'text': '#f0f0f0', 'sub': '#c6c6c6', 'faint': '#9a9a9a',
        'brand': '#4d84ff', 'brandSoft': '#26303f', 'brandLine': '#3a4757',
        'ok': '#4fae72', 'okSoft': '#1c241e',
        'warn': '#d79a4a', 'warnSoft': '#2a2418',
        'err': '#f0666b', 'errSoft': '#2a1b1b',
        'chip': '#333333', 'code': '#232323',
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dark = False
        self._watch()

    def _watch(self):
        self._dark = self._is_dark()
        try:
            from core.common.theme_manager import theme_manager
            theme_manager.theme_changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001
            pass

    def _is_dark(self):
        try:
            from core.common.theme_manager import theme_manager
            return bool(theme_manager.is_dark_theme())
        except Exception:  # noqa: BLE001
            return False

    def _on_theme_changed(self, *_args):
        self._dark = self._is_dark()
        self.changed.emit()

    def _palette(self):
        return self.DARK if self._dark else self.LIGHT

    def _get(self, key):
        return self._palette()[key]

    dark = Property(bool, lambda self: self._dark, notify=changed)
    bg = Property(str, lambda self: self._get('bg'), notify=changed)
    card = Property(str, lambda self: self._get('card'), notify=changed)
    cardHover = Property(str, lambda self: self._get('cardHover'), notify=changed)
    border = Property(str, lambda self: self._get('border'), notify=changed)
    borderStrong = Property(str, lambda self: self._get('borderStrong'), notify=changed)
    lineSoft = Property(str, lambda self: self._get('lineSoft'), notify=changed)
    text = Property(str, lambda self: self._get('text'), notify=changed)
    sub = Property(str, lambda self: self._get('sub'), notify=changed)
    faint = Property(str, lambda self: self._get('faint'), notify=changed)
    brand = Property(str, lambda self: self._get('brand'), notify=changed)
    brandSoft = Property(str, lambda self: self._get('brandSoft'), notify=changed)
    brandLine = Property(str, lambda self: self._get('brandLine'), notify=changed)
    ok = Property(str, lambda self: self._get('ok'), notify=changed)
    okSoft = Property(str, lambda self: self._get('okSoft'), notify=changed)
    warn = Property(str, lambda self: self._get('warn'), notify=changed)
    warnSoft = Property(str, lambda self: self._get('warnSoft'), notify=changed)
    err = Property(str, lambda self: self._get('err'), notify=changed)
    errSoft = Property(str, lambda self: self._get('errSoft'), notify=changed)
    chip = Property(str, lambda self: self._get('chip'), notify=changed)
    code = Property(str, lambda self: self._get('code'), notify=changed)
