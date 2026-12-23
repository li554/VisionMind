# SPDX-License-Identifier: MIT
"""主窗口外壳的 QML 版：左侧导航栏与底部状态栏。

标题栏暂时保留原生 QMenuBar 叠加（界面与插件会把自己的 QMenu 挂进标题栏菜单，
见 main_window.py 的 build_menus/add_menu），所以这里只接管导航栏与状态栏，
视觉色表统一取自 core/qml_support/theme.py（注入成 QML 的 Tokens）。

导航栏用 Mixin 而不是直接继承：core/main_window.py 里的 NavigationBar 不能在这里
导入（main_window -> title_bar -> shell_qml 会成环），由 main_window 组类。
"""

import base64
import os

from PySide6.QtCore import QBuffer, QIODevice, QObject, Property, Signal, Slot
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget

from core.qml_support.host import QmlHost, qml_dir
from core.qml_support.models import DictListModel
from core.qml_support.theme import ThemeBridge


# ---------------------------------------------------------------- 工具
def icon_data_uri(icon, size=64):
    """QIcon / AppIcon → PNG data URI，供 QML 的 Image 直接显示。

    AppIcon 每次调用都会按**当前主题**重新取一张 QIcon（_light/_dark 两套 SVG），
    所以切主题后重新生成 data URI，图标就会跟着变；直接传 QIcon 则永远得到注册
    那一刻的快照——亮主题下白图标看不见，原因就在这里。
    """
    if icon is None:
        return ''
    try:
        source = icon.icon() if hasattr(icon, 'icon') else icon
        pixmap = source.pixmap(size, size)
        if pixmap is None or pixmap.isNull():
            return ''
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(buffer, 'PNG')
        data = bytes(buffer.data())
        buffer.close()
        return 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')
    except Exception:  # noqa: BLE001
        return ''


def app_icon_data_uri(size=48):
    """应用图标（标题栏左上角用），缺失时返回空串。"""
    try:
        from core.common.app_paths import resource_root
        path = os.path.join(resource_root(), 'resources', 'icons', 'app.png')
        if not os.path.exists(path):
            return ''
        from PySide6.QtGui import QPixmap
        pixmap = QPixmap(path)
        if pixmap.isNull():
            return ''
        pixmap = pixmap.scaled(
            size, size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        pixmap.save(buffer, 'PNG')
        data = bytes(buffer.data())
        buffer.close()
        return 'data:image/png;base64,' + base64.b64encode(data).decode('ascii')
    except Exception:  # noqa: BLE001
        return ''


# ---------------------------------------------------------------- 导航栏
class _NavModel(DictListModel):
    _roles = {
        Qt.ItemDataRole.UserRole + 1: 'key',
        Qt.ItemDataRole.UserRole + 2: 'text',
        Qt.ItemDataRole.UserRole + 3: 'icon',
        Qt.ItemDataRole.UserRole + 4: 'current',
    }


class NavRailBridge(QObject):
    """导航栏桥：把 route 列表给 QML，点击回传 route key。"""

    itemsChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._top = _NavModel(self)
        self._bottom = _NavModel(self)

    @Property(QObject, notify=itemsChanged)
    def topItems(self):  # noqa: N802 - QML 属性名
        return self._top

    @Property(QObject, notify=itemsChanged)
    def bottomItems(self):  # noqa: N802 - QML 属性名
        return self._bottom

    def set_rows(self, top_rows, bottom_rows):
        self._top.set_rows(top_rows)
        self._bottom.set_rows(bottom_rows)
        self.itemsChanged.emit()

    @Slot(str)
    def select(self, route_key):
        rail = self.parent()
        activate = getattr(rail, '_activate', None)
        if callable(activate):
            activate(route_key)


class _LayoutStub:
    """兼容 NavigationBar._bottom_layout.count()（老代码用它算插入下标）。"""

    def __init__(self, owner):
        self._owner = owner

    def count(self):
        return len(self._owner._bottom_items) + 1


class NavRailMixin:
    """把 NavigationBar 的 48px 图标栏换成 QML 实现（接口完全一致）。"""

    def _init_ui(self):
        # QWidget 版是 48px 纯图标栏；QML 版图标下面带名称，需要宽一点
        self.setFixedWidth(64)
        self._specs = {}
        self._bottom_layout = _LayoutStub(self)
        self._nav_bridge = NavRailBridge(self)
        self._nav_theme = ThemeBridge(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        page = os.path.join(qml_dir(), 'AppUi', 'NavRail.qml')
        self._nav_host = QmlHost(
            page, self._nav_bridge, parent=self,
            object_name='NavRailQml', tokens=self._nav_theme,
        )
        layout.addWidget(self._nav_host)
        if not self._nav_host.load_ok:
            print('[Shell] 导航栏 QML 装载失败: %s' % self._nav_host.load_error)

    # ── 查询 ──
    def bottom_insert_index(self):
        return len(self._bottom_items)

    def widget(self, route_key):
        """QML 版没有 QToolButton，保留接口返回 None。"""
        return None

    def _refresh_nav(self):
        bridge = getattr(self, '_nav_bridge', None)
        if bridge is None:
            return

        def row(route_key):
            spec = self._specs.get(route_key) or {}
            return {
                'key': route_key,
                'text': spec.get('text', '') or route_key,
                # 优先用可重复解析的 icon_spec：QIcon 是快照，切主题不会变
                'icon': icon_data_uri(spec.get('icon_spec') or spec.get('icon')),
                'current': route_key == self._current,
            }

        bridge.set_rows(
            [row(k) for k in self._top_items],
            [row(k) for k in self._bottom_items],
        )

    # ── 修改 ──
    def addItem(self, route_key, icon, text, position='top', onClick=None,  # noqa: N802
                icon_spec=None):
        self._specs[route_key] = {
            'icon': icon, 'icon_spec': icon_spec,
            'text': text, 'onClick': onClick, 'position': position,
        }
        if position == 'bottom':
            self._bottom_items.append(route_key)
        else:
            self._top_items.append(route_key)
        self._refresh_nav()

    def insertItem(self, index, route_key, icon, text, position='top', onClick=None,  # noqa: N802
                   icon_spec=None):
        self._specs[route_key] = {
            'icon': icon, 'icon_spec': icon_spec,
            'text': text, 'onClick': onClick, 'position': position,
        }
        target = self._bottom_items if position == 'bottom' else self._top_items
        try:
            index = max(0, min(int(index), len(target)))
        except Exception:  # noqa: BLE001
            index = len(target)
        target.insert(index, route_key)
        self._refresh_nav()

    def setCurrentItem(self, route_key):  # noqa: N802
        if route_key in self._specs:
            self._current = route_key
            self._refresh_nav()

    def removeWidget(self, route_key):  # noqa: N802
        self._specs.pop(route_key, None)
        for target in (self._top_items, self._bottom_items):
            if route_key in target:
                target.remove(route_key)
        if self._current == route_key:
            self._current = None
        self._refresh_nav()

    def update_icons_for_theme(self):
        self._refresh_nav()

    def _activate(self, route_key):
        self.setCurrentItem(route_key)
        spec = self._specs.get(route_key) or {}
        callback = spec.get('onClick')
        if callback:
            callback()


# ---------------------------------------------------------------- 状态栏
class StatusBarBridge(QObject):
    messageChanged = Signal()
    maximizedChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._message = ''
        self._maximized = False
        self._window_radius = 14

    @Property(str, notify=messageChanged)
    def message(self):
        return self._message

    @Property(bool, notify=maximizedChanged)
    def maximized(self):
        return self._maximized

    @Property(int, notify=maximizedChanged)
    def windowRadius(self):  # noqa: N802 - QML 属性名
        """窗口圆角半径，最大化时为 0。"""
        return self._window_radius

    def set_window_radius(self, value):
        """由 FramelessWindow 广播：最大化时传 0，让下两角变直角。"""
        value = int(value)
        if value == self._window_radius:
            return
        self._window_radius = value
        self.maximizedChanged.emit()

    def set_maximized(self, value):
        value = bool(value)
        if value == self._maximized:
            return
        self._maximized = value
        self.maximizedChanged.emit()

    def set_message(self, text):
        text = '' if text is None else str(text)
        if text == self._message:
            return
        self._message = text
        self.messageChanged.emit()


class QmlStatusBar(QWidget):
    """QML 状态栏：提供 QStatusBar 最常用的 showMessage/clearMessage/currentMessage。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('CustomStatusBar')
        self.setFixedHeight(24)
        self._message = ''
        self._bridge = StatusBarBridge(self)
        self._theme = ThemeBridge(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        page = os.path.join(qml_dir(), 'AppUi', 'StatusBar.qml')
        self._host = QmlHost(
            page, self._bridge, parent=self,
            object_name='StatusBarQml', tokens=self._theme,
            # 透明清屏：窗口圆角靠 QML 让角，不透明清屏会在下两角露白底
            transparent=True,
        )
        layout.addWidget(self._host)
        if not self._host.load_ok:
            print('[Shell] 状态栏 QML 装载失败: %s' % self._host.load_error)

    def set_maximized(self, maximized):  # noqa: N802 - 供 FramelessWindow 同步圆角
        self._bridge.set_maximized(bool(maximized))

    def set_window_radius(self, radius):  # noqa: N802 - 供 FramelessWindow 同步圆角
        self._bridge.set_window_radius(int(radius))

    def showMessage(self, text, timeout=0):  # noqa: N802 - 对齐 QStatusBar
        self._message = '' if text is None else str(text)
        self._bridge.set_message(self._message)

    def clearMessage(self):  # noqa: N802
        self.showMessage('')

    def currentMessage(self):  # noqa: N802
        return self._message

    def addPermanentWidget(self, *args, **kwargs):  # noqa: N802
        """QStatusBar 的常驻控件在 QML 版里没有位置，静默忽略。"""


def create_status_bar(parent=None):
    """优先返回 QML 状态栏，装载失败回退原生 QStatusBar。"""
    try:
        bar = QmlStatusBar(parent)
        if bar._host.load_ok:
            return bar
        print('[Shell] 状态栏 QML 装载失败，回退原生状态栏: %s' % bar._host.load_error)
    except Exception as exc:  # noqa: BLE001
        print('[Shell] 状态栏 QML 初始化异常，回退原生状态栏: %s' % exc)

    from PySide6.QtWidgets import QStatusBar
    bar = QStatusBar(parent)
    bar.setObjectName('CustomStatusBar')
    bar.setFixedHeight(24)
    return bar
