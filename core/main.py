# SPDX-License-Identifier: AGPL-3.0-or-later
"""
VisionMind 插件化架构启动入口
"""
import sys
import os

# 将项目根目录加入 sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def _show_first_run_wizard(main_window):
    """非阻塞显示首启动向导。

    原实现用 ``exec()``（嵌套事件循环），向导显示期间主线程被这个模态循环占住：
    外部 MCP 调用投递到主线程后会一直等，直到 60s 同步超时。改为 ``show()``：
    仍然 ``setModal(True)``（用户必须处理完向导才能操作主窗口），但不阻塞
    主线程事件循环。向导自身的 accept/reject/closeEvent 仍会落盘 first_run.json。
    """
    from PySide6.QtCore import Qt
    from core.view.first_run_wizard import FirstRunWizard

    wizard = FirstRunWizard(main_window)
    wizard.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
    # 持有引用，避免 Python 侧被回收（关闭后由 WA_DeleteOnClose 释放）
    main_window._first_run_wizard = wizard
    wizard.show()


def main():
    # 解析路径参数（必须最早执行，早于 settings/config 等任何读路径的模块 import）。
    # --userdata 指定可写数据根；--home 指定只读资源根。启动器打包态注入，
    # 开发态不传参时 app_paths 回退项目根，行为与旧版一致。
    i = 1
    while i < len(sys.argv):
        if sys.argv[i] == '--userdata' and i + 1 < len(sys.argv):
            from core.common.app_paths import init_paths
            init_paths(userdata=sys.argv[i + 1])
            sys.argv = sys.argv[:i] + sys.argv[i + 2:]
            continue
        if sys.argv[i] == '--home' and i + 1 < len(sys.argv):
            from core.common.app_paths import init_paths
            init_paths(home=sys.argv[i + 1])
            sys.argv = sys.argv[:i] + sys.argv[i + 2:]
            continue
        i += 1

    # httpx 0.28 解析 NO_PROXY 里的 "[::1]" 会抛 InvalidURL，导致任何
    # OpenAI/httpx 客户端构造失败（表现为打开 AI 侧栏后程序退出），启动时先修掉
    from core.common.url_utils import sanitize_proxy_env
    _fixed_proxy = sanitize_proxy_env()
    if _fixed_proxy:
        print(f"[Proxy] 已修正 httpx 无法解析的 NO_PROXY 条目: {_fixed_proxy}")

    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import Qt

    # 解析命令行参数
    test_config = None
    for i, arg in enumerate(sys.argv[1:], 1):
        if arg == '--test' and i < len(sys.argv) - 1:
            test_config = sys.argv[i + 1]
            sys.argv = sys.argv[:i]  # 移除 --test 参数，避免 Qt 解析报错
            break

    # 高 DPI 支持
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    # DSH Web 侧栏(QWebEngineView)要求共享 OpenGL 上下文,须在 QApplication
    # 创建前设置
    if not QApplication.testAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts):
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)

    app = QApplication(sys.argv)
    app.setApplicationName("VisionMind")
    app.setOrganizationName("VisionMind")

    # 全局禁止 SpinBox/DoubleSpinBox 鼠标滚轮改值
    from PySide6.QtCore import QObject, QEvent
    from qfluentwidgets import SpinBox, DoubleSpinBox
    from PySide6.QtWidgets import QSpinBox, QDoubleSpinBox

    _spin_classes = (SpinBox, DoubleSpinBox, QSpinBox, QDoubleSpinBox)

    class _WheelBlocker(QObject):
        def eventFilter(self, obj, event):
            if isinstance(obj, _spin_classes) and event.type() == QEvent.Type.Wheel:
                return True
            if not isinstance(obj, QObject):
                return False
            return super().eventFilter(obj, event)

    app.installEventFilter(_WheelBlocker(app))

    # 设置应用图标(多尺寸,Windows 任务栏/Alt-Tab 需要 16/32 等小尺寸)
    from core.common.icons import build_app_icon
    app_icon = build_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    # 安装全局异常处理器（包含 Qt 消息处理器，过滤 QFont::setPointSize 等警告）
    from core.common.exception_handler import install_global_exception_handler
    install_global_exception_handler()

    # 1. 初始化核心组件
    from core.event_bus import EventBus, StateRouter
    from core.service.project_service import ProjectService
    from core.plugin_manager import PluginContext, PluginManager
    from core.main_window import MainWindow
    from core.common.action_registry import ActionRegistry

    event_bus = EventBus()
    state_router = StateRouter(event_bus)  # 全局状态路由器：唯一订阅 app:state_changed
    project_service = ProjectService()
    main_window = MainWindow()

    # 初始化 ActionRegistry 单例
    registry = ActionRegistry.instance()

    # 2. 构建 PluginContext
    context = PluginContext(main_window, event_bus)
    context.set_state_router(state_router)
    main_window.set_event_bus(event_bus)
    context.project_service = project_service
    project_service.set_event_bus(event_bus)  # 项目域服务发布 dashboard:projects_changed 事件

    # 3. 初始化 PluginManager
    # 插件目录在只读资源根（打包态为 <install>\app\plugins）；
    # plugins.json（启停状态）是可写配置：开发态为 core/plugins.json，
    # 打包态为 userdata/config/core/plugins.json（首次从模板复制）。
    from core.common.app_paths import resource_root, user_config_path
    plugins_dir = os.path.join(resource_root(), "plugins")
    config_path = user_config_path(os.path.join("core", "plugins.json"))

    pm = PluginManager(plugins_dir, config_path, context)
    pm.load_config()       # 读 core/plugins.json
    pm.discover_plugins()  # 扫描 plugins/ 目录
    pm.load_all()          # 按依赖顺序加载

    # 4. 创建并注册系统配置界面
    from core.view.config_interface import ConfigInterface
    from qfluentwidgets import FluentIcon as FIF
    config_interface = ConfigInterface()
    config_interface.set_plugin_manager(pm)
    config_interface.set_project_service(project_service)
    main_window.add_plugin_interface(config_interface, FIF.SETTING, "系统配置", order=100, position="bottom")

    # 4.1 注册模型管理页（packaging-plan P4：状态/下载/离线面板/云端占位）
    from core.view.model_manager_interface import ModelManagerInterface
    model_manager_interface = ModelManagerInterface()
    main_window.add_plugin_interface(model_manager_interface, FIF.DOWNLOAD, "模型管理", order=99, position="bottom")

    # 5. 注册内置 Action 和输入模拟器
    from core.common.builtin_actions import BuiltinActions
    from core.common.input_simulator import InputSimulator
    registry.register_instance(BuiltinActions())
    registry.register_instance(InputSimulator(main_window), prefix="input")
    # 注册 MainWindow 上的 @action 方法（如 switch_to）
    registry.register_instance(main_window, prefix="main")
    # 注册项目域服务（项目管理 action：project.*），并注册旧全名别名做过渡兼容
    registry.register_instance(project_service, prefix="project")
    for old, new in {
        "dashboard.project.delete_project_data": "project.delete_project_data",
        "dashboard.project.create_project_data": "project.create_project_data",
        "dashboard.project.load_project_data": "project.load_project_data",
        "dashboard.project.update_project_info": "project.update_project_info",
        "dashboard.project.get_image_count": "project.get_image_count",
    }.items():
        registry.register_alias(old, new)
    print(f"[ActionRegistry] 已注册 {len(registry)} 个 action")

    # 6. 显示主窗口
    main_window.show()

    # 无边框/透明窗口在 setWindowIcon 时原生句柄可能尚未创建，Windows
    # 任务栏图标会回落成默认程序图标；show 后补设一次确保图标生效
    if not app_icon.isNull():
        main_window.setWindowIcon(app_icon)
        app.setWindowIcon(app_icon)

    # 6.1 首启动向导（packaging-plan P5：环境摘要/推理来源/配置落盘/跳转模型页）。
    # 快速路径：is_first_run() 仅一次 stat；--test 录制回放不弹向导。
    if not test_config:
        from core.common import first_run
        if first_run.is_first_run():
            from PySide6.QtCore import QTimer as _QTimer
            print("[FirstRun] 检测到首启动，500ms 后弹出首启动向导")
            _QTimer.singleShot(500, lambda: _show_first_run_wizard(main_window))

    # 7. 自动化测试模式
    if test_config:
        from PySide6.QtCore import QTimer
        from core.common.test_engine import TestEngine

        config_file = os.path.join(PROJECT_ROOT, "config", test_config) if not os.path.isabs(test_config) else test_config
        if not os.path.exists(config_file):
            print(f"[TestRunner] 配置文件不存在: {config_file}")
        else:
            engine = TestEngine(main_window)
            if engine.load_scenarios(config_file):
                # 延迟 2 秒启动测试，等待界面完全加载
                QTimer.singleShot(2000, engine.start_tests)
                engine.all_tests_completed.connect(lambda s, t: print(f"\n[TestRunner] 测试完成: {s}/{t}"))
                print(f"[TestRunner] 已加载测试配置: {config_file}")
                print(f"[TestRunner] 共 {len(engine.scenarios)} 个场景，2 秒后开始执行...")

    # 8. 运行应用
    # 关闭兜底：正常路径是 MainWindow.closeEvent 排空后台工作；但若窗口不是通过
    # 标题栏关闭（或 Qt 自行退出），closeEvent 可能不触发。ShutdownCoordinator
    # 的 shutdown() 是幂等的，因此这里再挂一次作为最后一道防线，确保退出期不会
    # 出现 "QThread: Destroyed while thread '' is still running"。
    from core.lifecycle import ShutdownCoordinator
    app.aboutToQuit.connect(lambda: ShutdownCoordinator.instance().shutdown(5000))
    try:
        from core.common import mcp_core_launcher
        app.aboutToQuit.connect(mcp_core_launcher.on_app_quit)
    except Exception:
        pass

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
