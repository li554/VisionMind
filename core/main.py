# SPDX-License-Identifier: MIT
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


def _setup_plugin_watch(pm):
    """VISIONMIND_PLUGIN_WATCH=1 时轮询插件目录，改动后热重载（开发用，默认关闭）。"""
    if os.environ.get("VISIONMIND_PLUGIN_WATCH", "").strip().lower() not in ("1", "true", "yes", "on"):
        return None
    from PySide6.QtCore import QTimer

    state = {"snapshot": {}, "pending": {}}

    def _scan():
        snapshot = {}
        for pid, meta in list(pm.plugin_meta.items()):
            folder = meta.get("_folder_path") or ""
            latest = 0.0
            for root, dirs, files in os.walk(folder):
                dirs[:] = [d for d in dirs if d != "__pycache__"]
                for name in files:
                    if not name.endswith((".py", ".json", ".md")):
                        continue
                    try:
                        latest = max(latest, os.path.getmtime(os.path.join(root, name)))
                    except OSError:
                        pass
            snapshot[pid] = latest
        return snapshot

    state["snapshot"] = _scan()

    def _tick():
        import time as _time
        current = _scan()
        now = _time.time()
        for pid, mtime in current.items():
            if pid in state["snapshot"] and mtime > state["snapshot"][pid]:
                state["pending"][pid] = now
        state["snapshot"] = current
        for pid, since in list(state["pending"].items()):
            if now - since < 1.5:
                continue
            state["pending"].pop(pid, None)
            if pid in pm.plugins:
                print("[PluginManager] 检测到插件 %s 有更新，热重载" % pid)
                pm.reload_plugin(pid)
            else:
                print("[PluginManager] 检测到插件 %s 有更新（未加载，跳过）" % pid)

    timer = QTimer()
    timer.timeout.connect(_tick)
    timer.start(1000)
    pm._watch_timer = timer
    print("[PluginManager] 插件监听已开启（VISIONMIND_PLUGIN_WATCH=1）")
    return timer


def main():
    # 解析路径参数（必须最早执行，早于 settings/config 等任何读路径的模块 import）。
    # --userdata 指定可写数据根；--home 指定只读资源根。两者都可显式覆盖；
    # 不传参时开发态与打包态默认都使用用户目录下的可写数据根。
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

    # Qt 默认会把 QML 缓存写到 %LOCALAPPDATA%\VisionMind\VisionMind\cache
    # （OrganizationName + ApplicationName 各一层）；显式指向用户数据根下的
    # cache/qmlcache，保持“VisionMind/{cache,config,...}”扁平布局。
    try:
        from core.common.app_paths import configure_qml_disk_cache
        configure_qml_disk_cache()
    except Exception as exc:  # noqa: BLE001 - 缓存目录设置失败不能阻断启动
        print("[app_paths] 设置 QML 缓存目录失败（已忽略）: %s" % exc)

    # httpx 不会自动读取 Windows 系统代理：从 PyCharm/快捷方式启动时，
    # 若进程没继承 HTTP_PROXY，先补读注册表再构造客户端，避免外网请求直连超时。
    # 显式设置了代理环境变量时完全尊重用户配置。
    from core.common.url_utils import apply_system_proxy, sanitize_proxy_env
    from core.backend.formats.base import debug_enabled as _debug_enabled
    _system_proxy = apply_system_proxy()
    if _system_proxy and _debug_enabled():
        print("[Proxy] 未检测到代理环境变量，已启用系统代理")
    # httpx 0.28 解析 NO_PROXY 里的 "[::1]" 会抛 InvalidURL，导致任何
    # OpenAI/httpx 客户端构造失败（表现为打开 AI 侧栏后程序退出），启动时先修掉
    _fixed_proxy = sanitize_proxy_env()
    # 这是「已经处理好了」的提示，不是错误；首次启动后每次都要看到它只会干扰
    # 用户，因此默认静默，排查代理问题时用 VISIONMIND_DEBUG=1 打开
    if _fixed_proxy and _debug_enabled():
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
    # 共享 OpenGL 上下文：进程内已无 QWebEngineView，但 Qt Quick 的 SceneGraph
    # 与 QmlHost 的多个 QuickWindow 共享一份 GL 上下文更稳（历史上由 DSH Web
    # 侧栏引入，保留成本为零），须在 QApplication 创建前设置。
    if not QApplication.testAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts):
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)

    # 图形栈兜底：部分显卡驱动在 Qt RHI 上会 fail-fast 崩溃（crash 日志里表现为
    # 连续 "SKIA: Failed to begin write access"，Python 层兜不住）。默认不动，
    # 只留一个自救开关：VISIONMIND_RHI=software 走软件渲染。
    _rhi = (os.environ.get("VISIONMIND_RHI") or "").strip().lower()
    if _rhi in ("software", "sw", "cpu"):
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseSoftwareOpenGL)
        print("[Main] VISIONMIND_RHI=software -> 使用软件渲染")
    elif _rhi in ("desktop", "opengl", "gl"):
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_UseDesktopOpenGL)
        print("[Main] VISIONMIND_RHI=desktop -> 使用桌面 OpenGL")

    app = QApplication(sys.argv)
    app.setApplicationName("VisionMind")
    app.setOrganizationName("VisionMind")

    # QML 控件风格必须在任何 import QtQuick.Controls 的 QML 加载前设成 Basic：
    # shadcn 组件要自定义 contentItem/background，原生风格下会被忽略。
    # 放在这里而不是 QmlHost 里：插件加载时才建 QML 页，那时再 setStyle 已经太晚。
    try:
        from core.qml_support.host import ensure_basic_style
        ensure_basic_style()
    except Exception as exc:  # noqa: BLE001
        print('[Main] 设置 QML 控件风格失败: %s' % exc)

    # 全局禁止 SpinBox/DoubleSpinBox 鼠标滚轮改值
    from PySide6.QtCore import QObject, QEvent
    from PySide6.QtWidgets import QSpinBox, QDoubleSpinBox

    _spin_classes = (QSpinBox, QDoubleSpinBox)

    class _WheelBlocker(QObject):
        def eventFilter(self, obj, event):
            if isinstance(obj, _spin_classes) and event.type() == QEvent.Type.Wheel:
                return True
            if not isinstance(obj, QObject):
                return False
            return super().eventFilter(obj, event)

    app.installEventFilter(_WheelBlocker(app))

    # 主题模块首次导入可能发生在下面的 install_dialog_title_theme 里；这里先
    # 显式初始化一次，确保启动时应用调色板就是当前主题（否则深色主题下
    # 菜单/对话框会拿到浅色调色板，出现「深色菜单底 + 黑字」）。
    try:
        from core.common.theme_manager import theme_manager as _theme_manager
        from core.common.widgets.theme_colors import apply_app_palette as _apply_app_palette
        _apply_app_palette(_theme_manager.get_current_theme())
    except Exception as exc:  # noqa: BLE001
        print('[Main] 应用调色板初始化失败: %s' % exc)

    # 普通 QDialog 用的是系统标题栏，Windows 深色系统下切到亮色主题会「黑标题栏 +
    # 白内容」；这里统一按当前主题染色（主窗口是无边框自绘，不受影响）。
    try:
        from core.common.widgets.theme_colors import install_dialog_title_theme
        _title_theme_filter = install_dialog_title_theme(app)
    except Exception as exc:  # noqa: BLE001
        print('[Main] 安装对话框标题栏主题失败: %s' % exc)

    # 设置应用图标(多尺寸,Windows 任务栏/Alt-Tab 需要 16/32 等小尺寸)
    from core.common.icons import build_app_icon
    app_icon = build_app_icon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    # 安装全局异常处理器（包含 Qt 消息处理器，过滤 QFont::setPointSize 等警告）
    from core.common.exception_handler import install_global_exception_handler
    install_global_exception_handler()

    # 崩溃标记：启动写、正常退出删。上次的标记没被删掉说明进程是硬崩的
    # （C++ 层访问冲突，Python 的 excepthook 都不会跑），等主窗口出来后提示一次。
    from core.common.crash_marker import mark_running, notify_previous_abnormal_exit
    from core.common import breadcrumb as _breadcrumb
    _breadcrumb.mark("app.exception_handler_ready")
    _previous_crash = mark_running()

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
    _breadcrumb.mark("app.main_window_created")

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
    # plugins.json（启停状态）写入 <用户数据根>/config/plugins.json
    # （首次从 core/plugins.json 模板复制，不修改源码树）。
    from core.common.app_paths import plugins_config_path, resource_root, user_plugins_dir
    # 内置插件随程序放在 plugins/；用户安装的插件独立放用户目录，程序更新
    # 只替换内置目录时不会覆盖或删除用户插件。插件启停/来源仍记录在
    # plugins.json（按插件 id 合并两个目录的扫描结果）。
    plugins_dir = os.path.join(resource_root(), "plugins")
    user_plugins = user_plugins_dir()
    config_path = plugins_config_path()

    pm = PluginManager([plugins_dir, user_plugins], config_path, context)
    pm.load_config()       # 读 core/plugins.json
    pm.discover_plugins()  # 扫描 plugins/ 目录

    # 3.1 播种内置能力：det/seg/obb 与 6 种标注格式走"内置插件"的同一条贡献点通路，
    #     因此它们天然优先，插件只需声明增量能力。
    from core.plugin_registry import contribution_registry
    contribution_registry.apply_builtin()

    # 内置导入源（labelme 目录 / YOLO 目录 / COCO json）与内置任务、格式同理，
    # 先占住 id，插件只能用未被占用的导入源 id。
    from core.backend.importers import ensure_builtin_importers
    ensure_builtin_importers()

    # 界面知识（对话框/面板/快捷键）全部在启动末尾由自动扫描登记，插件再补自己的声明。
    # 对话框内容在后台用 AST 静态解析：Agent 不必等用户点开任何对话框
    try:
        from core.common.dialog_scan import scan_async as _scan_dialogs_async
        _scan_dialogs_async()
    except Exception as _exc:  # noqa: BLE001
        print(f"[DialogScan] 启动后台扫描未启动: {_exc!r}")

    if os.environ.get("VISIONMIND_DEBUG", "").strip().lower() in ("1", "true", "yes", "on"):
        print(f"[Contribution] 已生效贡献点: {contribution_registry.counts()}")

    pm.load_all()          # 按依赖顺序加载

    # 3.1.1 开发态可选：轮询插件文件变更并热重载（VISIONMIND_PLUGIN_WATCH=1）
    _setup_plugin_watch(pm)

    # 3.2 恢复用户自定义模型：类别来自模型插件的贡献点，必须等 load_all 之后。
    #     annotation 插件加载时也会恢复一次，这里靠"已注册跳过"保持幂等；
    #     失败项（插件被禁用/类别已删除）统一提示一次，避免模型静默消失。
    from core.backend.core import (
        register_custom_models_from_config,
        report_custom_model_failures,
        report_orphan_instances,
    )
    report_custom_model_failures(register_custom_models_from_config())
    # 类型未注册的实例（插件被禁用/卸载）记录仍留在 core.json，明确提示一次。
    report_orphan_instances()

    # 页面装配统一走 QML 外观（QWidget 版页面已移除）。
    def _make_model_manager_page():
        from core.view.model_manager_qml_page import ModelManagerQmlPage
        return ModelManagerQmlPage()

    def _make_config_page():
        from core.view.config_qml_page import ConfigQmlPage
        return ConfigQmlPage()

    # 4. 创建并注册系统配置界面
    from core.common.icons import AppIcon
    # 用自绘图标而不是 QStyle.standardIcon：系统标准图标是 Windows 原生彩色图形，
    # 与导航栏其它 2px 描边图标风格不一致，也不跟随明暗主题。
    _settings_icon = AppIcon.SETTING.icon()
    config_page = _make_config_page()
    config_page.set_plugin_manager(pm)
    config_page.set_project_service(project_service)
    # icon_spec 传 AppIcon 实例：导航栏据此按当前主题重新取图，传 QIcon 会固化主题色
    main_window.add_plugin_interface(config_page, _settings_icon, "系统配置", order=100,
                                     position="bottom", icon_spec=AppIcon.SETTING)

    # 4.1 注册模型管理页（packaging-plan P4：状态/下载/离线面板/云端占位）
    model_page = _make_model_manager_page()
    main_window.add_plugin_interface(model_page, AppIcon.MODEL.icon(), "模型管理", order=99,
                                     position="bottom", icon_spec=AppIcon.MODEL)

    # 5. 注册内置 Action 和输入模拟器
    from core.common.builtin_actions import BuiltinActions
    from core.common.input_simulator import InputSimulator
    # 宿主动作统一归属 core 组（plugin="core"），插件动作由 PluginManager 打标签
    registry.register_instance(BuiltinActions(), plugin="core")
    registry.register_instance(InputSimulator(main_window), prefix="input", plugin="core")
    # 注册 MainWindow 上的 @action 方法（如 switch_to）
    registry.register_instance(main_window, prefix="main", plugin="core")
    # 注册项目域服务（项目管理 action：project.*），并注册旧全名别名做过渡兼容
    registry.register_instance(project_service, prefix="project", plugin="core")
    # 插件管理域 action（plugin.*）：插件/贡献点/能力/服务体检与热重载，供 Agent 调用
    registry.register_instance(pm, prefix="plugin", plugin="core")
    # 评测域 action（eval.*）：在项目 val 集上评测模型，记录落 .visionmind/evaluations/
    from core.service.evaluator_service import EvaluatorService
    registry.register_instance(EvaluatorService(project_service), prefix="eval", plugin="core")
    # 远端服务器域 action（remote.*）：服务器列表/模型目录，核心能力，不随标注插件启停
    from core.service.remote_server_service import RemoteServerService
    registry.register_instance(RemoteServerService(), prefix="remote", plugin="core")

    # 动作检索/详解（agent 与自动化测试界面共用）
    from core.common.action_meta_service import ActionQueryService
    registry.register_instance(ActionQueryService(main_window), prefix="action", plugin="core")
    # 界面知识（agent 回答「按钮在哪 / 有什么对话框」）
    from core.common.ui_guide_service import UiGuideService
    registry.register_instance(UiGuideService(main_window), prefix="ui", plugin="core")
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
    _breadcrumb.mark("app.main_window_shown")

    # 6.0 上次未正常退出提示：延迟到主窗口可见之后，避免挡住启动；
    #     --test 回放不弹，免得干扰自动化。
    if _previous_crash and not test_config:
        from PySide6.QtCore import QTimer as _QTimerCrash
        _QTimerCrash.singleShot(
            1200, lambda: notify_previous_abnormal_exit(_previous_crash, main_window)
        )

    # 6.1 界面知识收尾：把 load_all 之后才注册的内置页面（系统配置/模型管理）
    #     一并扫进界面地图，并确保对话框静态扫描已完成 —— Agent 首问即命中。
    try:
        scanned_pages = pm._scan_built_pages()
        from core.common.dialog_scan import ensure_dialog_scan
        report = ensure_dialog_scan()
        from core.common import shortcut_scan
        shortcut_count = shortcut_scan.ensure_registered(main_window)
        if report.get("status") in ("ok", "cached"):
            print(f"[UIIndex] 界面知识就绪：新扫页面 {scanned_pages} 个，"
                  f"对话框 {report.get('count', 0)} 个（{report.get('elapsed_ms', 0)}ms），"
                  f"快捷键 {shortcut_count} 个，"
                  f"已扫页面 {len(getattr(main_window, '_plugin_interfaces', {}) or {})} 个",
                  flush=True)
    except Exception as _exc:  # noqa: BLE001
        print(f"[UIIndex] 启动界面扫描失败: {_exc!r}")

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
            if first_run.has_existing_user_data():
                # 老用户/升级用户：状态标记缺失不代表首次使用，补记完成且不弹向导。
                try:
                    first_run.mark_completed({
                        "inference": "local", "skipped": True, "existing_user": True})
                    print("[FirstRun] 检测到已有用户数据，跳过首次启动向导")
                except OSError as _exc:
                    print(f"[FirstRun] 已有用户数据，但写入完成标记失败（忽略）: {_exc}")
            else:
                from PySide6.QtCore import QTimer as _QTimer
                print("[FirstRun] 检测到首启动，500ms 后弹出首启动向导")
                _QTimer.singleShot(500, lambda: _show_first_run_wizard(main_window))

    # 7. 自动化测试模式
    if test_config:
        from PySide6.QtCore import QTimer
        from core.common.test_engine import TestEngine

        if os.path.isabs(test_config):
            config_file = test_config
        else:
            from core.common.app_paths import flow_configs_dir
            config_file = os.path.join(flow_configs_dir(), test_config)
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
    def _on_about_to_quit():
        _breadcrumb.mark("app.about_to_quit")
        ShutdownCoordinator.instance().shutdown(5000)
        # 兜底：没登记到 ShutdownCoordinator 的临时线程也一并收口。
        # 必须在释放模型之前——提前释放会让仍在推理的 worker 拿到空权重。
        try:
            from core.common.thread_guard import default_keeper
            if not default_keeper().drain_all(3000):
                print("[main] 退出期仍有线程未退出（引用由 keeper 持有，交给进程回收）")
        except Exception as exc:  # noqa: BLE001
            print(f"[main] 退出排空线程失败: {exc}")
        # 线程排空之后再释放模型：提前释放会让仍在推理的 worker 拿到空权重
        try:
            from core.common import resource_monitor
            resource_monitor.log_snapshot("shutdown")
        except Exception:  # noqa: BLE001
            pass
        try:
            from core.backend.core import release_all_models
            release_all_models()
        except Exception as exc:  # noqa: BLE001
            print(f"[main] 退出释放模型失败: {exc}")

    app.aboutToQuit.connect(_on_about_to_quit)
    try:
        from core.mcp import launcher as mcp_core_launcher
        app.aboutToQuit.connect(mcp_core_launcher.on_app_quit)
    except Exception:
        pass
    try:
        from core.server import launcher as local_server_launcher
        app.aboutToQuit.connect(local_server_launcher.on_app_quit)
    except Exception:
        pass

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
