# SPDX-License-Identifier: MIT
"""DSH 侧栏色表：QML 版 Agent 侧栏专用语义色。

为什么不复用 core/qml_support/theme.py 的 ThemeBridge：那套是应用级灰阶
（bg/card/text/brand），而侧栏要的是 DSH 前端那组语义 token（base/layer2/
bubble/borderL1-3…）。结构沿用 dsh.css，数值向插件页靠拢：底色直接取
theme.py 的 bg/card/chip/code（深色 #1e1e1e 系、浅色 #f3f4f6 系），文字色
与间距度量仍按 DSH 数值，两版并排才不刺眼。

颜色字符串一律写 QML 的 #AARRGGBB。CSS 的 #RRGGBBAA 和 rgba(r,g,b,a) 函数式
写法 QML 都不认：QColor('rgba(255, 255, 255, 0.10)').isValid() 返回 False，
而无效 color 会被渲染成不透明纯黑 —— 描边和 hover 底就全变成黑框。透明度
写在最前面两位：10% 白 = #1AFFFFFF。
"""

from PySide6.QtCore import Property, QObject, Signal


class DshTokens(QObject):
    """QML 色表（context property 名 Dsh），跟随 ThemeManager 主题。"""

    changed = Signal()

    DARK = {
        # 底色对齐插件页（core/qml_support/theme.py 的 DARK bg/card/chip/code）
        'base': '#1e1e1e', 'layer2': '#262626', 'bubble': '#2d3034',
        'inputMajor': '#272727', 'selector': '#333333', 'codeBlock': '#232323',
        'text1': '#f2f3f5', 'text2': '#c4c8ca', 'text3': '#9a9ea3',
        'text4': '#81858c', 'textDim': '#61666b',
        # 半透明中性描边：#AARRGGBB，0x0F/0x1A/0x29/0x14 = 6%/10%/16%/8%
        'borderL1': '#0FFFFFFF',
        'borderL2': '#1AFFFFFF',
        'borderL3': '#29FFFFFF',
        'hover': '#14FFFFFF',
        'info': '#679efe', 'infoHover': '#4176e6',
        'success': '#22c55e', 'error': '#f25a5a', 'warn': '#f59e0b',
    }
    LIGHT = {
        # 浅色也贴插件页（theme.py LIGHT bg/card/chip/code）
        'base': '#f3f4f6', 'layer2': '#ffffff', 'bubble': '#edf3fe',
        'inputMajor': '#ffffff', 'selector': '#f0f0f0', 'codeBlock': '#fafafa',
        'text1': '#0f1115', 'text2': '#545557', 'text3': '#7f8287',
        'text4': '#979da6', 'textDim': '#adb2b8',
        'borderL1': '#0A000000',
        'borderL2': '#1A000000',
        'borderL3': '#29000000',
        'hover': '#0F263148',
        'info': '#4176e6', 'infoHover': '#679efe',
        'success': '#22c55e', 'error': '#ec1313', 'warn': '#f59e0b',
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._dark = self._is_dark()
        try:
            from core.common.theme_manager import theme_manager
            theme_manager.theme_changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001 - 没有主题管理器时固定深色
            pass

    # ── 主题 ──
    def _is_dark(self) -> bool:
        try:
            from core.common.theme_manager import theme_manager
            return bool(theme_manager.is_dark_theme())
        except Exception:  # noqa: BLE001
            return True

    def _on_theme_changed(self, *_args):
        self._dark = self._is_dark()
        self.changed.emit()

    def _palette(self):
        return self.DARK if self._dark else self.LIGHT

    def _get(self, key):
        return self._palette()[key]

    dark = Property(bool, lambda self: self._dark, notify=changed)
    base = Property(str, lambda self: self._get('base'), notify=changed)
    layer2 = Property(str, lambda self: self._get('layer2'), notify=changed)
    bubble = Property(str, lambda self: self._get('bubble'), notify=changed)
    inputMajor = Property(str, lambda self: self._get('inputMajor'), notify=changed)
    selector = Property(str, lambda self: self._get('selector'), notify=changed)
    codeBlock = Property(str, lambda self: self._get('codeBlock'), notify=changed)
    text1 = Property(str, lambda self: self._get('text1'), notify=changed)
    text2 = Property(str, lambda self: self._get('text2'), notify=changed)
    text3 = Property(str, lambda self: self._get('text3'), notify=changed)
    text4 = Property(str, lambda self: self._get('text4'), notify=changed)
    textDim = Property(str, lambda self: self._get('textDim'), notify=changed)
    borderL1 = Property(str, lambda self: self._get('borderL1'), notify=changed)
    borderL2 = Property(str, lambda self: self._get('borderL2'), notify=changed)
    borderL3 = Property(str, lambda self: self._get('borderL3'), notify=changed)
    hover = Property(str, lambda self: self._get('hover'), notify=changed)
    info = Property(str, lambda self: self._get('info'), notify=changed)
    infoHover = Property(str, lambda self: self._get('infoHover'), notify=changed)
    success = Property(str, lambda self: self._get('success'), notify=changed)
    error = Property(str, lambda self: self._get('error'), notify=changed)
    warn = Property(str, lambda self: self._get('warn'), notify=changed)

    # ── 度量（CSS 里的 px 直接照搬，QML 无需换算）──
    radiusBubble = Property(int, lambda self: 20, constant=True)
    # web .composer-card 是 22px，放在窄侧栏里过圆；收到 14，与卡片 14px 外边距同量级
    radiusCard = Property(int, lambda self: 14, constant=True)
    radiusIo = Property(int, lambda self: 12, constant=True)
    fsBody = Property(int, lambda self: 14, constant=True)
    lhBody = Property(int, lambda self: 26, constant=True)
    indent = Property(int, lambda self: 24, constant=True)
    fontFamily = Property(str, lambda self: 'Microsoft YaHei UI', constant=True)
    fontMono = Property(str, lambda self: 'Consolas', constant=True)
