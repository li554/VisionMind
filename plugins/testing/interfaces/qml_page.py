"""QML 版自动化测试页 — QQuickWidget 内嵌，样式与布局全在 plugins/testing/qml/。

QML 内部控件不是 QWidget，ui_scanner 扫不到，界面知识靠 plugin.json 的
contributes.uiGuide 声明（declared 层）。加载失败时由调用方回退到 QWidget 版。
"""
import os

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from core.common.app_paths import resource_root

from .qml_bridge import TestQmlBridge


def qml_dir():
    """QML 所在目录；VISIONMIND_TEST_QML 可指向别的目录（测试/试验用）"""
    override = os.environ.get('VISIONMIND_TEST_QML', '').strip()
    if override:
        return override
    return os.path.join(resource_root(), 'plugins', 'testing', 'qml')


def qml_import_path():
    """第三方 QML 模块目录（core/qml 下的 Shadcn 与 LucideIcons）

    这两个模块由仓库自带（源码见 core/qml/README.md），用目录 + qmldir 方式注册，
    不需要 qrc 或 C++ 插件。VISIONMIND_QML_IMPORTS 可指向别处（试验用）。
    """
    override = os.environ.get('VISIONMIND_QML_IMPORTS', '').strip()
    if override:
        return override
    return os.path.join(resource_root(), 'core', 'qml')


def qml_entry():
    return os.path.join(qml_dir(), 'TestPage.qml')


class TestQmlPage(QWidget):
    """包一层 QWidget 以适配 Interface/register_interface 的 QWidget 契约"""

    def __init__(self, interface, parent=None):
        super().__init__(parent)
        self.setObjectName('TestQmlPage')
        self._interface = interface
        # bridge/theme 挂到 QApplication 上：QML 场景销毁（页面卸载/进程退出）时
        # 绑定仍会重算，若它们已随页面回收就会刷 Cannot read property 'x' of null。
        app = QApplication.instance()
        self.bridge = TestQmlBridge(interface, app if app is not None else self)
        self._bridge_owned = app is None
        self.load_ok = False
        self.load_error = ''
        self._view = None
        self._actions_refreshed = False

        entry = qml_entry()
        if not os.path.exists(entry):
            self.load_error = '缺少 QML 入口文件: %s' % entry
            return

        try:
            from PySide6.QtQuickWidgets import QQuickWidget
        except Exception as exc:
            self.load_error = 'QQuickWidget 不可用: %s' % exc
            return

        # shadcn 组件自己画 contentItem/background，只有非原生风格才允许定制
        # （应用默认是 Fusion，不切 Basic 会一直刷 "current style does not support customization"）。
        # 统一走 ensure_basic_style：main.py 启动时已经设过，这里只是兜底，
        # 重复调用 setStyle 会在 QML 已加载后产生 'must be called before loading QML' 警告。
        try:
            from core.qml_support.host import ensure_basic_style
            ensure_basic_style()
        except Exception as exc:  # noqa: BLE001
            print('[TestingQML] 设置 QML 控件风格失败: %s' % exc)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        view = QQuickWidget(self)
        view.setObjectName('TestQmlView')
        view.setResizeMode(QQuickWidget.SizeRootObjectToView)
        # 模块导入路径必须在 setSource 之前注册，否则 import Shadcn 解析失败
        try:
            view.engine().addImportPath(qml_import_path())
        except Exception as exc:
            print('[TestingQML] 注册 QML 模块路径失败: %s' % exc)
        layout.addWidget(view, 1)
        self._view = view

        # QML 拿到 QObject 后默认按 JS 所有权管理，会被 GC 掉变成 null，
        # 必须显式声明 C++ 侧持有（这是 bridge/model 突然为 null 的根因）。
        try:
            from PySide6.QtQml import QQmlEngine
            for obj in (self.bridge, self.bridge.theme, self.bridge.step_model,
                        self.bridge.action_model, self.bridge.param_model,
                        self.bridge.log_model, self.bridge.suite,
                        self.bridge.suite.model):
                QQmlEngine.setObjectOwnership(obj, QQmlEngine.ObjectOwnership.CppOwnership)
        except Exception as exc:
            print('[TestingQML] 设置对象所有权失败: %s' % exc)

        self._context = view.rootContext()
        self._context.setContextProperty('testBridge', self.bridge)
        # 名字叫 Tokens 而不是 Theme：import Shadcn 后 Theme 是库里的 singleton，
        # 同名 context property 会解析歧义。Tokens 只提供语义色与深浅标志。
        self._context.setContextProperty('Tokens', self.bridge.theme)

        view.setSource(QUrl.fromLocalFile(entry))
        status = view.status()
        if status != QQuickWidget.Status.Ready:
            errors = '; '.join(e.toString() for e in view.errors()[:5])
            self.load_error = 'QML 加载失败(status=%s): %s' % (status.name, errors or '未知错误')
            return
        if view.rootObject() is None:
            self.load_error = 'QML 根对象为空'
            return
        self.load_ok = True
        # 退出/卸载前先清空场景：否则 QQuickWidget 析构期会重算绑定并刷
        # “Cannot read property ... of null”噪声（bridge 已先销毁）
        try:
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self.shutdown)
        except Exception:
            pass

    # ───────── 对外 ─────────

    def showEvent(self, event):
        """首次显示补刷一次动作库：页面构造时注册表可能还没填满"""
        super().showEvent(event)
        if self._actions_refreshed or not self.load_ok:
            return
        self._actions_refreshed = True
        try:
            self.bridge.refresh_quiet()
        except Exception as exc:  # noqa: BLE001
            print('[TestingQML] 刷新动作库失败: %s' % exc)

    def reload(self):
        """从界面数据重新载入（切页/外部改动后同步）"""
        if not self.load_ok:
            return
        try:
            self.bridge.load_from_interface()
        except Exception as exc:
            print('[TestingQML] 重新载入失败: %s' % exc)

    def shutdown(self):
        """清空 QML 场景（避免析构期绑定报错）"""
        view = self._view
        if view is None:
            return
        self._view = None
        try:
            self.bridge.suite.shutdown()
        except Exception:
            pass
        try:
            view.setSource(QUrl())
        except Exception:
            pass

    def root_object(self):
        return self._view.rootObject() if self._view is not None else None

    def grab_image(self):
        """截取 QML 画面（离屏验证/自检用）；QQuickWidget 需 grabFramebuffer"""
        view = self._view
        if view is None:
            return None
        try:
            image = view.grabFramebuffer()
            if image is not None and not image.isNull():
                return image
        except Exception:
            pass
        return self.grab()
