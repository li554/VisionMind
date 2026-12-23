# SPDX-License-Identifier: MIT
from core.plugin_manager import IPlugin, PluginContext


class AnnotationPlugin(IPlugin):
    @staticmethod
    def plugin_id(): return "annotation"

    @staticmethod
    def plugin_name(): return "手动标注"

    @staticmethod
    def plugin_icon(): return "TAG"

    @staticmethod
    def dependencies(): return ["dashboard"]

    @staticmethod
    def _create_interface(project_service):
        """创建标注界面：只有 QML 一版（画布仍是 QWidget，其余由 QML 渲染）。"""
        from .interfaces.annotation_interface import AnnotationInterface
        return AnnotationInterface(project_service, None)

    def on_load(self, ctx: PluginContext):
        from core.event_bus import StateType

        self.interface = self._create_interface(ctx.project_service)
        # 先注册领域服务，让 @action(scope="agent") 优先注册
        ctx.register_service(self.interface.manual, prefix="annotation")
        ctx.register_service(self.interface.auto, prefix="annotation")
        ctx.register_interface(self.interface, "TAG", "手动标注", order=2)
        self.interface.set_event_bus(ctx.event_bus)
        self.interface.manual.set_event_bus(ctx.event_bus)
        self._ctx = ctx
        # 声明响应的统一状态事件（核心 StateRouter 统一接收 app:state_changed 后按 type 分发）
        self._handlers = {
            StateType.IMAGE_CHANGED:       self.interface.on_annotation_image_changed,
            StateType.ANNOTATIONS_CHANGED: self.interface.on_annotations_changed,
            StateType.RULES_CHANGED: self.interface.on_rules_changed,
            StateType.CATEGORIES_CHANGED:  self.interface.on_categories_changed,
            StateType.FILTERS_CHANGED:     self.interface.on_filters_changed,
            StateType.DATASETS_CHANGED:    self.interface.on_datasets_changed,
            StateType.HARD_SAMPLE_CHANGED: self.interface.on_hard_sample_changed,
            StateType.TASK_MODE_CHANGED:   self.interface.on_task_mode_changed,
            StateType.BATCH_PROGRESS:      self.interface.on_batch_progress,
            StateType.PROJECTS_CHANGED:    self.interface.on_projects_changed,
            StateType.PROJECT_SELECTED:    self.on_project_changed,
        }
        ctx.register_state_handlers(self._handlers)

        # 插件自身设置统一由 config.json 的 schema 自动生成配置页
        # （见 设置 → 插件管理 → 手动标注 配置）。「远程服务器」的登记与本机服务端
        # 启停已经在设置页的远程服务器面板里（core/view/config_qml_page.py），
        # 不再注册 QWidget 配置卡片。

        # 先声明本插件对外开放的四个扩展点（consumers/actions/hooks/panels），
        # 其他插件随后就能用同一套 ctx.contribute 往里加东西——内核不必知道标注。
        from plugins.annotation.extension_points import declare
        self._extension_points = declare(ctx)

        # 画布交互族目录：内置 8 族之外，插件可注册全新交互（直线/曲线等）。
        # 画布事件入口会优先询问注册的 handler；返回 True 表示该事件被接管。
        from plugins.annotation import behaviors as annotation_behaviors
        self._behavior_point = annotation_behaviors.declare(ctx)

        # 绘制模式目录：画布交互模式从它解析，第三方插件可追加新模式
        # （新模式可以复用内置交互族，也可以引用上面注册的新交互族）。
        from plugins.annotation import drawing_modes as annotation_modes
        self._mode_point = annotation_modes.declare(ctx)
        annotation_modes.contribute_builtin(ctx)

        # 工具目录同样做成扩展点：工具栏按钮从它生成，第三方插件可追加新工具。
        from plugins.annotation import tools as annotation_tools
        self._tool_point = annotation_tools.declare(ctx)
        annotation_tools.contribute_builtin(ctx)
        # 扩展点追加工具后补建工具栏按钮（只追加缺口，不重建已有按钮）。
        ctx.on_extension_changed(self._tool_point, self._on_tools_changed)

        # 把历史硬编码的三条标注模式贡献成消费点：
        # 界面菜单 / Agent 都从扩展点枚举，插件可以再追加自己的模式（如 promptgen）。
        self._register_builtin_consumers(ctx)

    def _on_tools_changed(self, _point_id: str = ""):
        """annotation.tools 变更：界面已建则补建缺口按钮。"""
        iface = getattr(self, "interface", None)
        if iface is None:
            return
        try:
            iface.refresh_annotation_tools()
        except Exception:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).exception("[Annotation] 追加工具按钮失败")

    def _register_builtin_consumers(self, ctx: PluginContext):
        """贡献 text / example / model 三条内置消费点。"""

        from plugins.annotation.extension_points import POINT_CONSUMERS, ConsumerSpec

        def _executor(mode: str):
            def run(payload: dict) -> dict:
                auto = getattr(self.interface, "auto", None)
                if auto is None:
                    return {"status": "error", "message": "标注服务未就绪"}
                # 内置模式仍走原有实现（能力校验由 service 内部负责，行为与历史一致）
                return auto.one_click_by_current(
                    mode=mode,
                    text=(payload.get("text") or ""),
                    reference_annotation=payload.get("reference_annotation"),
                    task_mode=payload.get("task_type") or None,
                )
            return run

        specs = (
            ("text", "基于文本标注", 10),
            ("example", "基于示例标注", 20),
            ("model", "基于普通模型标注", 30),
        )
        for cid, label, order in specs:
            ctx.contribute(
                POINT_CONSUMERS, cid,
                ConsumerSpec(id=cid, label=label, executor=_executor(cid),
                             scope="both", order=order, owner="annotation",
                             description="内置标注模式（标注插件提供）"),
                order=order)

    def on_unload(self, ctx: PluginContext):
        ctx.unregister_state_handlers(self._handlers)
        ctx.remove_interface(self.interface)
        self.interface = None

    def on_project_changed(self, project_info):
        if hasattr(self.interface, 'set_project'):
            self.interface.set_project(project_info)
        # Agent 或对话框选项目后，把主窗口切到标注界面，让用户看见操作过程。
        # 启动恢复项目走 AnnotationInterface.init_project() 直连 set_project，不经过本事件，因此不会误切。
        self._ensure_visible()

    def _ensure_visible(self):
        """当前页不是标注界面时切过去（已在标注界面则什么都不做）。"""
        ctx = getattr(self, "_ctx", None)
        if ctx is None or self.interface is None:
            return
        try:
            main_window = getattr(ctx, "_main_window", None)
            stack = getattr(main_window, "stackedWidget", None)
            if stack is not None and stack.currentWidget() is self.interface:
                return
            ctx.switch_to(self.interface)
            print("[AnnotationPlugin] 已切换到标注界面")
        except Exception as exc:  # 导航失败不应影响项目加载
            print(f"[AnnotationPlugin] 切换标注界面失败: {exc}")
