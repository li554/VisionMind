# SPDX-License-Identifier: MIT
"""按当前主题取色的 QWidget 侧小工具。

QML 页通过 context property `Tokens` 拿到色板；QWidget 写的对话框过去把
"深色主题好看" 的颜色直接写死（比如 <code>color: rgba(255,255,255,0.5)</code>），
一换到亮色主题就是白字白底、看不见。这里把同一套色板
（core/qml_support/theme.py 的 ThemeBridge.LIGHT / DARK）暴露成函数，
QWidget 侧不要再硬编码色值。

另外 `apply_titlebar_theme()` 处理普通 QDialog 的 Windows 原生标题栏：
Windows 深色模式下系统标题栏是黑的，程序切到亮色主题后会变成
「黑标题栏 + 白内容」，这里把它染成和界面同色。
"""

import sys


def is_dark():
    """当前是否深色主题（唯一来源是 ThemeManager，取不到时按亮色处理）。"""
    try:
        from ..theme_manager import theme_manager
        return bool(theme_manager.is_dark_theme())
    except Exception:  # noqa: BLE001
        return False


def palette():
    """返回当前主题的色板字典（与 QML 的 Tokens 完全同源）。"""
    from core.qml_support.theme import ThemeBridge
    return ThemeBridge.DARK if is_dark() else ThemeBridge.LIGHT


def color(key, default=None):
    value = palette().get(key)
    if value:
        return value
    return default or palette().get('text', '')


def text():
    return color('text')


def sub():
    return color('sub')


def faint():
    return color('faint')


def brand():
    return color('brand')


def border():
    return color('border')


def card():
    return color('card')


def bg():
    return color('bg')


def hover_bg():
    """行 hover 的淡色底：亮色下压暗、暗色下提亮。"""
    return 'rgba(255, 255, 255, 0.06)' if is_dark() else 'rgba(0, 0, 0, 0.05)'


def soft_bg():
    """比 hover 更淡的一层底（拖放区、占位块）。"""
    return 'rgba(255, 255, 255, 0.04)' if is_dark() else 'rgba(0, 0, 0, 0.03)'


def err():
    """错误提示文字色（亮色主题下不能用浅红，否则浅底上看不见）。"""
    return color('err')


def warn():
    """警告提示文字色。"""
    return color('warn')


def apply_dialog_palette(widget):
    """把当前主题色板写进 widget 的调色板，让文字色和背景色同源。

    有些对话框子控件不走 QSS（自己 new 的 QLabel / QTextEdit / QListWidget），
    颜色完全由 QPalette 决定。深色主题下 qfluentwidgets 把 palette 设成白字，
    一旦某个控件背景被硬编码成浅色，就成了「白字浅底、看不见」。
    这里把 Window/Base/Text/WindowText 一并改成同一套 Tokens：
    文字与背景永远来自同一主题，不会再出现白字落在浅色底上的情况。
    """
    from PySide6.QtGui import QColor, QPalette

    window = QColor(bg())
    fg = QColor(text())
    base_color = QColor(card())

    pal = widget.palette()
    pal.setColor(QPalette.ColorRole.Window, window)
    pal.setColor(QPalette.ColorRole.WindowText, fg)
    pal.setColor(QPalette.ColorRole.Base, base_color)
    pal.setColor(QPalette.ColorRole.AlternateBase, base_color)
    pal.setColor(QPalette.ColorRole.Text, fg)
    pal.setColor(QPalette.ColorRole.Button, window)
    pal.setColor(QPalette.ColorRole.ButtonText, fg)
    pal.setColor(QPalette.ColorRole.ToolTipBase, base_color)
    pal.setColor(QPalette.ColorRole.ToolTipText, fg)
    widget.setPalette(pal)


def apply_app_palette(theme=None):
    """把整个应用的 QPalette 对齐到当前主题色板。

    theme 可显式传 'light'/'dark'：ThemeManager 初始化时模块里的全局实例
    还没赋值，走 is_dark() 会 ImportError 并被当成亮色，启动时调色板就
    永远是浅色（深色主题下菜单/对话框会变成浅底）。显式传主题可以绕开
    这个循环导入。不传时保持原行为（运行期 is_dark() 正常）。
    """
    try:
        from PySide6.QtGui import QColor, QPalette
        from PySide6.QtWidgets import QApplication
    except Exception:  # noqa: BLE001
        return
    app = QApplication.instance()
    if app is None:
        return
    from core.qml_support.theme import ThemeBridge
    from core.common.theme_qss import tokens
    dark = is_dark() if theme is None else str(theme).lower().endswith('dark')
    colors = ThemeBridge.DARK if dark else ThemeBridge.LIGHT
    derived = tokens('dark' if dark else 'light')
    pal = app.palette()
    roles = {
        QPalette.ColorRole.Window: colors['bg'],
        QPalette.ColorRole.WindowText: colors['text'],
        QPalette.ColorRole.Base: colors['card'],
        QPalette.ColorRole.AlternateBase: colors['bg'],
        QPalette.ColorRole.Text: colors['text'],
        QPalette.ColorRole.Button: colors['bg'],
        QPalette.ColorRole.ButtonText: colors['text'],
        QPalette.ColorRole.ToolTipBase: colors['card'],
        QPalette.ColorRole.ToolTipText: colors['text'],
        QPalette.ColorRole.PlaceholderText: colors['faint'],
        QPalette.ColorRole.Highlight: colors['brand'],
        QPalette.ColorRole.HighlightedText: derived['selectionText'],
    }
    for role, value in roles.items():
        pal.setColor(role, QColor(value))
    app.setPalette(pal)


def apply_titlebar_theme(widget):
    """让 Windows 原生标题栏跟随应用主题（非 Windows / 取不到窗口时静默跳过）。

    只对带系统标题栏的窗口有意义（普通 QDialog）；无边框窗口自己画标题栏，
    不受影响。DWMWA_USE_IMMERSIVE_DARK_MODE 在新系统是 20、老系统是 19，
    两个都试一次；Windows 11 再顺手把标题栏底色和文字色染成界面同色。
    """
    if not sys.platform.startswith('win'):
        return
    try:
        import ctypes
        hwnd = int(widget.winId())
        if hwnd <= 0:
            return
        dwm = ctypes.windll.dwmapi
        dark = 1 if is_dark() else 0
        value = ctypes.c_int(dark)
        for attr in (20, 19):
            if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value),
                                         ctypes.sizeof(value)) == 0:
                break
        # Windows 11 22000+ 才认识这两个属性，失败就算了
        try:
            caption = ctypes.c_int(_colorref(bg()))
            text_color = ctypes.c_int(_colorref(text()))
            dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption),
                                      ctypes.sizeof(caption))
            dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_color),
                                      ctypes.sizeof(text_color))
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass


def install_dialog_title_theme(app):
    """给所有带系统标题栏的顶层窗口按主题染色，含之后新创建的对话框。

    打印/消息框（MessageBoxBase）、QmlFormDialog、普通 QDialog 都会命中；
    主窗口是无边框自绘标题栏，被 FramelessWindowHint 条件排除。
    返回过滤器对象，调用方要持有引用。
    """
    from PySide6.QtCore import QEvent, QObject, Qt
    from PySide6.QtWidgets import QWidget

    class _TitleThemeFilter(QObject):
        def eventFilter(self, obj, event):
            if event.type() != QEvent.Type.Show or not isinstance(obj, QWidget):
                return False
            try:
                if obj.isWindow() and not (obj.windowFlags()
                                           & Qt.WindowType.FramelessWindowHint):
                    apply_titlebar_theme(obj)
            except Exception:  # noqa: BLE001
                pass
            return False

    filt = _TitleThemeFilter(app)
    app.installEventFilter(filt)
    try:
        from ..theme_manager import theme_manager

        def _refresh(*_args):
            for win in app.topLevelWidgets():
                try:
                    if (win.isWindow() and win.isVisible()
                            and not (win.windowFlags()
                                     & Qt.WindowType.FramelessWindowHint)):
                        apply_titlebar_theme(win)
                except Exception:  # noqa: BLE001
                    pass

        theme_manager.theme_changed.connect(_refresh)
    except Exception:  # noqa: BLE001
        pass
    return filt


def _colorref(hex_color):
    """'#rrggbb' → Windows COLORREF（0x00bbggrr，注意顺序是反的）。"""
    value = hex_color.lstrip('#')
    if len(value) == 3:
        value = ''.join(ch * 2 for ch in value)
    try:
        r = int(value[0:2], 16)
        g = int(value[2:4], 16)
        b = int(value[4:6], 16)
    except Exception:  # noqa: BLE001
        return 0
    return (b << 16) | (g << 8) | r
