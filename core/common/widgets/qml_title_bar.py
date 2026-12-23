# SPDX-License-Identifier: MIT
"""QML 版标题栏。

原生 QMenuBar 仍然由这里持有：界面与插件会把 QMenu 直接挂进它的菜单栏
（main_window.py 的 build_menus / add_menu），所以不能丢；QML 只负责背景、
应用名、拖拽区、录制徽标、AI 开关与三个窗口按钮，菜单栏作为子控件叠在
菜单区（QSS 里 #GlobalMenuBar 已是透明背景）。

拖拽/最大化还原继续复用 CustomTitleBar 的鼠标事件实现，用 QCursor 位置
合成 QMouseEvent 转发过去，行为与原版完全一致。
"""

import os

from PySide6.QtCore import QEvent, QObject, Property, QPointF, Signal, Slot, QTimer, Qt
from PySide6.QtGui import QCursor, QMouseEvent
from PySide6.QtWidgets import QMenuBar, QVBoxLayout

from core.common.theme_manager import theme_manager
from core.common.widgets.title_bar import CustomTitleBar
from core.qml_support.host import QmlHost, qml_dir
from core.qml_support.theme import ThemeBridge
from core.view.shell_qml import app_icon_data_uri


class _AiToggleShim:
    """main_window 会 getattr(_ai_toggle_btn).setChecked(...)，这里转发给 QML。"""

    def __init__(self, bar):
        self._bar = bar

    def setChecked(self, checked):  # noqa: N802
        self._bar.set_ai_checked(checked)

    def isChecked(self):  # noqa: N802
        return self._bar.ai_checked()


class _WindowButtonShim:
    """窗口按钮占位。

    CustomTitleBar 的 _on_maximize / _drag_area_mouse_move_event 会调
    self.btn_maximize.set_maximized(...)，QML 版没有 QWidget 按钮：
    这里只把状态转给 QML（图标随最大化切换），窗口动作仍由父类完成。
    """

    def __init__(self, bar):
        self._bar = bar

    def set_maximized(self, maximized):  # noqa: N802
        bridge = getattr(self._bar, "_bridge", None)
        if bridge is not None:
            bridge.set_maximized(bool(maximized))

    def setVisible(self, visible):  # noqa: N802 - 接口兼容（父类可能调）
        return None

    def set_window_radius(self, radius):  # noqa: N802
        bridge = getattr(self._bar, "_bridge", None)
        if bridge is not None:
            bridge.set_window_radius(radius)


class TitleBarBridge(QObject):
    titleChanged = Signal()
    metaChanged = Signal()
    radiusChanged = Signal()

    def __init__(self, bar):
        super().__init__(bar)
        self._bar = bar
        self._title = ''
        self._app_icon = ''
        self._menu_left = 160
        self._recording_visible = False
        self._recording_text = ''
        self._ai_checked = False
        self._maximized = False
        self._window_radius = 14

    # ── 属性 ──
    @Property(str, notify=titleChanged)
    def title(self):
        return self._title

    @Property(str, notify=metaChanged)
    def appIcon(self):  # noqa: N802 - QML 属性名
        return self._app_icon

    @Property(int, notify=metaChanged)
    def menuLeft(self):  # noqa: N802
        return self._menu_left

    @Property(bool, notify=metaChanged)
    def recordingVisible(self):  # noqa: N802
        return self._recording_visible

    @Property(str, notify=metaChanged)
    def recordingText(self):  # noqa: N802
        return self._recording_text

    @Property(bool, notify=metaChanged)
    def aiChecked(self):  # noqa: N802
        return self._ai_checked

    @Property(bool, notify=metaChanged)
    def maximized(self):
        return self._maximized

    @Property(int, notify=radiusChanged)
    def windowRadius(self):  # noqa: N802 - QML 属性名
        """窗口圆角半径；最大化时为 0（贴边直角）。"""
        return self._window_radius

    def set_window_radius(self, value):
        value = int(value)
        if value == self._window_radius:
            return
        self._window_radius = value
        self.radiusChanged.emit()

    # ── 更新 ──
    def set_title(self, title):
        title = '' if title is None else str(title)
        if title == self._title:
            return
        self._title = title
        self.titleChanged.emit()

    def set_app_icon(self, data_uri):
        data_uri = data_uri or ''
        if data_uri == self._app_icon:
            return
        self._app_icon = data_uri
        self.metaChanged.emit()

    def set_menu_left(self, value):
        value = int(value)
        if value == self._menu_left:
            return
        self._menu_left = value
        self.metaChanged.emit()

    def set_recording(self, visible, text=''):
        visible = bool(visible)
        text = text or ''
        if visible == self._recording_visible and text == self._recording_text:
            return
        self._recording_visible = visible
        self._recording_text = text
        self.metaChanged.emit()

    def set_ai_checked(self, checked):
        checked = bool(checked)
        if checked == self._ai_checked:
            return
        self._ai_checked = checked
        self.metaChanged.emit()

    def set_maximized(self, value):
        value = bool(value)
        if value == self._maximized:
            return
        self._maximized = value
        self.metaChanged.emit()

    # ── 交互（QML 调用）──
    @Slot()
    def dragPress(self):  # noqa: N802
        self._bar._on_drag_press()

    @Slot()
    def dragMove(self):  # noqa: N802
        self._bar._on_drag_move()

    @Slot()
    def dragRelease(self):  # noqa: N802
        self._bar._on_drag_release()

    @Slot()
    def dragDoubleClick(self):  # noqa: N802
        self._bar._on_drag_double_click()

    @Slot()
    def minimize(self):
        self._bar._on_minimize()

    @Slot()
    def maximize(self):
        self._bar._on_maximize()

    @Slot()
    def close(self):
        self._bar._on_close()

    @Slot()
    def toggleAi(self):  # noqa: N802
        self._bar._on_ai_toggle()

    @Slot()
    def openAppMenu(self):  # noqa: N802 - QML 属性名
        """「?」帮助菜单：关于/快速上手、复制诊断、日志目录、反馈、检查更新。

        检查更新只打开官方发布页（或 VISIONMIND_RELEASE_URL 覆盖的页面），
        由用户在浏览器里决定是否下载；不会自动下载或执行任何远程内容。
        """
        from PySide6.QtGui import QCursor
        from PySide6.QtWidgets import QApplication, QMenu, QToolTip
        from core.common import diagnostics

        bar = self._bar
        window = bar._main_window or bar.window()
        menu = QMenu(bar)
        act_about = menu.addAction('关于 / 帮助与快速上手')
        menu.addSeparator()
        act_copy = menu.addAction('复制诊断信息')
        act_logs = menu.addAction('打开日志目录')
        menu.addSeparator()
        act_issue = menu.addAction('反馈问题（GitHub Issues）')
        act_update = menu.addAction('检查更新（打开官方发布页）')

        chosen = menu.exec(QCursor.pos())
        if chosen is act_about:
            from core.common.widgets.about_dialog import show_about_dialog
            show_about_dialog(parent=window)
        elif chosen is act_copy:
            text = diagnostics.copy_diagnostics()
            app = QApplication.instance()
            ok = bool(app is not None and app.clipboard().text() == text)
            QToolTip.showText(
                QCursor.pos(),
                '诊断信息已复制到剪贴板（密钥与凭据已隐藏）。' if ok
                else '复制诊断信息失败。',
                bar,
            )
        elif chosen is act_logs:
            if not diagnostics.open_logs_directory():
                QToolTip.showText(
                    QCursor.pos(),
                    '无法打开日志目录，请手动访问：%s' % (diagnostics.logs_dir() or '（未取得路径）'),
                    bar,
                )
        elif chosen is act_issue:
            url = diagnostics.issues_url()
            if not diagnostics.open_url(url):
                QToolTip.showText(QCursor.pos(), '无法打开浏览器，请手动访问：%s' % url, bar)
        elif chosen is act_update:
            url = diagnostics.release_url()
            if not diagnostics.open_url(url):
                QToolTip.showText(QCursor.pos(), '无法打开浏览器，请手动访问：%s' % url, bar)


class QmlTitleBar(CustomTitleBar):
    """标题栏的 QML 实现：接口与 CustomTitleBar 一致。"""

    def _init_ui(self):
        self._last_drag_area_size = None
        self._intent_widget = None
        self._ai_checked = False
        self._ai_shim = _AiToggleShim(self)
        self._menu_left = 160
        self._sync_timer = None

        self._menu_bar = QMenuBar(self)
        self._menu_bar.setObjectName('GlobalMenuBar')
        self._menu_bar.setFixedHeight(40)

        self._bridge = TitleBarBridge(self)
        self._theme = ThemeBridge(self)
        # 父类（_on_maximize / 拖拽还原）按 QWidget 按钮实现窗口动作，
        # 这里补三个转发器，崩溃点就是缺了 btn_maximize。
        self.btn_minimize = _WindowButtonShim(self)
        self.btn_maximize = _WindowButtonShim(self)
        self.btn_close = _WindowButtonShim(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        page = os.path.join(qml_dir(), 'AppUi', 'TitleBar.qml')
        self._host = QmlHost(
            page, self._bridge, parent=self,
            object_name='TitleBarQml', tokens=self._theme,
            # 透明清屏：窗口是圆角（QWidget 侧 setMask + QML 侧让角），
            # 不透明清屏会在角部露出 QQuickWidget 的默认白底。
            transparent=True,
        )
        layout.addWidget(self._host)
        if not self._host.load_ok:
            print('[Shell] 标题栏 QML 装载失败: %s' % self._host.load_error)

        self._bridge.set_app_icon(app_icon_data_uri())
        window = self._main_window
        self._bridge.set_title(window.windowTitle() if window else '')
        self._sync_menu_geometry()

        # 菜单由 build_menus/add_menu 随时增删，QMenuBar 没有变更信号，轮询宽度
        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(400)
        self._sync_timer.timeout.connect(self._sync_menu_geometry)
        self._sync_timer.start()

        try:
            theme_manager.theme_changed.connect(self._on_theme_changed)
        except Exception:  # noqa: BLE001
            pass

    # ── AI 按钮（main_window 直接访问这个私有属性）──
    @property
    def _ai_toggle_btn(self):
        return self._ai_shim

    def ai_checked(self):
        return self._ai_checked

    def set_ai_checked(self, checked):
        self._ai_checked = bool(checked)
        self._bridge.set_ai_checked(self._ai_checked)

    # ── 菜单与布局 ──
    def _sync_menu_geometry(self):
        if not getattr(self, '_menu_bar', None) or not getattr(self, '_bridge', None):
            return
        window = self._main_window
        title = window.windowTitle() if window else ''
        try:
            from PySide6.QtGui import QFont, QFontMetrics
            font = QFont()
            font.setPixelSize(13)
            text_width = QFontMetrics(font).horizontalAdvance(title)
        except Exception:  # noqa: BLE001
            text_width = len(title) * 8

        left = 12 + 20 + 8 + text_width + 20
        left = max(120, min(int(left), max(120, self.width() // 3)))
        available = max(0, self.width() - left - 220)
        need = self._menu_bar.sizeHint().width()
        self._menu_bar.setGeometry(left, 0, min(available, need), 40)
        self._menu_bar.raise_()
        if left != self._menu_left:
            self._menu_left = left
            self._bridge.set_menu_left(left)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._sync_menu_geometry()
        self._reposition_intent_if_needed()

    def changeEvent(self, event):  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            window = self._main_window
            bridge = getattr(self, '_bridge', None)
            if bridge is not None:
                bridge.set_maximized(bool(window and window.isMaximized()))

    def set_window_radius(self, radius):  # noqa: N802 - 由 FramelessWindow 广播
        """窗口圆角半径变化（最大化时传 0），转给 QML 让根节点跟着改 radius。"""
        bridge = getattr(self, '_bridge', None)
        if bridge is not None:
            bridge.set_window_radius(int(radius))

    # ── 标题 / 录制 ──
    def update_title(self, title):
        self._bridge.set_title(title)
        self._sync_menu_geometry()

    def show_recording(self, step_count=0):
        self._bridge.set_recording(True, '● REC %d' % int(step_count))

    def update_recording_count(self, step_count):
        self._bridge.set_recording(True, '● REC %d' % int(step_count))

    def hide_recording(self):
        self._bridge.set_recording(False, '')

    def add_menu(self, menu_title, actions):
        super().add_menu(menu_title, actions)
        self._sync_menu_geometry()

    def clear_menus(self):
        super().clear_menus()
        self._sync_menu_geometry()

    def _update_window_button_icons(self, theme=None):
        """QML 侧自己画窗口按钮，无需重绘图标。"""

    def _on_theme_changed(self, *_args):
        self._sync_menu_geometry()

    # ── 拖拽：复用 CustomTitleBar 的鼠标事件实现 ──
    def _synthetic_mouse_event(self, kind):
        position = QCursor.pos()
        point = QPointF(position)
        return QMouseEvent(
            kind, point, point, point,
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )

    def _on_drag_press(self):
        self._drag_area_mousePressEvent(self._synthetic_mouse_event(QEvent.Type.MouseButtonPress))

    def _on_drag_move(self):
        if self._drag_pos is None:
            return
        self._drag_area_mouse_move_event(self._synthetic_mouse_event(QEvent.Type.MouseMove))

    def _on_drag_release(self):
        self._drag_area_mouse_release_event(self._synthetic_mouse_event(QEvent.Type.MouseButtonRelease))

    def _on_drag_double_click(self):
        self._on_maximize()


def create_title_bar(parent=None):
    """优先 QML 标题栏，装载失败回退原生 CustomTitleBar。"""
    try:
        bar = QmlTitleBar(parent)
        if bar._host.load_ok:
            return bar
        print('[Shell] 标题栏 QML 装载失败，回退原生标题栏: %s' % bar._host.load_error)
    except Exception as exc:  # noqa: BLE001
        print('[Shell] 标题栏 QML 初始化异常，回退原生标题栏: %s' % exc)
    return CustomTitleBar(parent)
