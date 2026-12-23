# SPDX-License-Identifier: MIT
"""QML 页面装载器：一个 QWidget 里包一个 QQuickWidget。

自动化测试页踩过的坑都在这里一次性处理：
- Shadcn 组件自定义 contentItem/background，必须先切 Controls 的 Basic 风格，
  否则 QML 日志会一直刷 "current style does not support customization"；
- core/qml 必须在 setSource 之前 addImportPath，否则 import Shadcn 失败；
- 桥对象不设 CppOwnership（设了 QML 侧取到 null），改由 Python 强引用持有；
- 退出前要 setSource(QUrl()) 清场景，否则析构期绑定重算会刷 null 噪声。
"""

import os

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWidgets import QVBoxLayout, QWidget

from core.common.app_paths import resource_root

_STYLE_READY = False

# 排队等待延迟清场景的 QmlHost（强引用，避免 Python 侧提前回收）
_PENDING_SHUTDOWNS = set()


def deferred_shutdown(host, delay_ms=0):
    """把 QmlHost.shutdown() 推迟到当前事件处理结束之后。

    为什么不能在 QML 槽里直接调：QML 按钮的 onClicked 处理器里执行
    view.setSource(QUrl()) 会销毁正在执行该信号处理器的对象，Qt 直接以
    Fatal 中止进程：

        Object 0x... destroyed while one of its QML signal handlers is in
        progress. This behavior is NOT supported!

    因此确认/表单对话框在 done() 里只排队，等事件循环转一圈再清场景。
    """
    if host is None:
        return
    _PENDING_SHUTDOWNS.add(host)

    def _run():
        _PENDING_SHUTDOWNS.discard(host)
        try:
            from shiboken6 import isValid
        except Exception:  # noqa: BLE001 - 没有 shiboken 时按存活处理
            isValid = None
        try:
            if isValid is not None and not isValid(host):
                return
            host.shutdown()
        except (RuntimeError, ReferenceError):
            pass          # 对话框已随父对象销毁，场景一并回收了
        except Exception:  # noqa: BLE001
            pass

    QTimer.singleShot(int(delay_ms), _run)


def qml_dir():
    """QML 模块根目录（core/qml）：Shadcn 与 LucideIcons 都挂在这下面。"""
    override = os.environ.get('VISIONMIND_QML_IMPORTS', '').strip()
    if override:
        return override
    return os.path.join(resource_root(), 'core', 'qml')


def ensure_basic_style():
    """把 QML Controls 风格切成 Basic（幂等，失败只打印一次）。"""
    global _STYLE_READY
    if _STYLE_READY:
        return
    try:
        from PySide6.QtQuickControls2 import QQuickStyle
        QQuickStyle.setStyle('Basic')
        _STYLE_READY = True
    except Exception as exc:  # noqa: BLE001
        print('[QmlHost] 设置 QML 控件风格失败: %s' % exc)


class QmlHost(QWidget):
    """把某个 .qml 页面装进 QWidget，供 Interface 注册使用。

    用法：
        host = QmlHost(qml_file, bridge, parent=self, object_name='XxxQmlView')
        if host.load_ok: ...
    失败时 load_error 有原因，调用方回退到旧 QWidget 实现即可。
    """

    def __init__(self, qml_file, bridge, parent=None, object_name='QmlView',
                 tokens=None, context_name='bridge', transparent=False):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.load_ok = False
        self.load_error = ''
        self._bridge = bridge
        self._qml_file = qml_file
        self._view = None
        self._context = None

        if not qml_file or not os.path.exists(qml_file):
            self.load_error = '缺少 QML 入口文件: %s' % qml_file
            return

        try:
            from PySide6.QtQuickWidgets import QQuickWidget
        except Exception as exc:  # noqa: BLE001
            self.load_error = 'QQuickWidget 不可用: %s' % exc
            return

        ensure_basic_style()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        view = QQuickWidget(self)
        view.setObjectName(object_name + 'Quick')
        view.setResizeMode(QQuickWidget.ResizeMode.SizeRootObjectToView)
        if transparent:
            # 浮层（如 @ 弹层）用圆角矩形当背景，窗口四角必须透出下层页面
            try:
                from PySide6.QtCore import Qt as _Qt
                view.setAttribute(_Qt.WidgetAttribute.WA_TranslucentBackground)
                view.setClearColor(_Qt.GlobalColor.transparent)
            except Exception as exc:  # noqa: BLE001
                print('[QmlHost] 设置透明背景失败: %s' % exc)
        try:
            view.engine().addImportPath(qml_dir())
        except Exception as exc:  # noqa: BLE001
            print('[QmlHost] 注册 QML 模块路径失败: %s' % exc)
        layout.addWidget(view, 1)
        self._view = view

        # 不设 QQmlEngine.setObjectOwnership(CppOwnership)：实测对 Python 定义的
        # QObject 设了之后，QML 侧取到的 context property 会求值成 null
        # （bridge 与 tokens 都受影响）。这里改为在 Python 侧保存强引用，
        # 对象生命周期与页面一致，QML 绑定期间不会被回收。
        self._tokens = tokens
        self._hold = [bridge, tokens]
        for attr in ('step_model', 'action_model', 'param_model', 'log_model', 'theme',
                     'project_model', 'version_model', 'result_model', 'image_model',
                     'label_model', 'annotation_model'):
            child = getattr(bridge, attr, None)
            if child is not None:
                self._hold.append(child)
        self._context = view.rootContext()
        if context_name:
            self._context.setContextProperty(context_name, bridge)
        if tokens is not None:
            # 名字叫 Tokens 而不是 Theme：import Shadcn 后 Theme 是库里的 singleton
            self._context.setContextProperty('Tokens', tokens)

        view.setSource(QUrl.fromLocalFile(qml_file))
        if view.status() != QQuickWidget.Status.Ready:
            errors = '; '.join(e.toString() for e in view.errors()[:5])
            self.load_error = 'QML 加载失败(status=%s): %s' % (
                view.status().name, errors or '未知错误')
            return
        if view.rootObject() is None:
            self.load_error = 'QML 根对象为空'
            return
        self.load_ok = True

        try:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            if app is not None:
                app.aboutToQuit.connect(self.shutdown)
        except Exception:  # noqa: BLE001
            pass


    # ── 对外 ──
    def view(self):
        return self._view

    def qml_source(self) -> str:
        """当前 QML 入口文件路径（界面知识扫描用它补静态文案，不依赖控件树）。"""
        return str(self._qml_file or "")

    def root_object(self):
        try:
            return self._view.rootObject() if self._view is not None else None
        except Exception:  # noqa: BLE001
            return None

    def shutdown(self):
        """清空 QML 场景（避免析构期绑定报错）。"""
        view = self._view
        if view is None:
            return
        self._view = None
        try:
            view.setSource(QUrl())
        except Exception:  # noqa: BLE001
            pass
