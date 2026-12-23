# SPDX-License-Identifier: MIT
from core.plugin_manager import IPlugin, PluginContext


class QualityPlugin(IPlugin):
    @staticmethod
    def plugin_id(): return "quality"

    @staticmethod
    def plugin_name(): return "图像质检"

    @staticmethod
    def plugin_icon(): return "SEARCH"

    @staticmethod
    def dependencies(): return ["dashboard"]

    @staticmethod
    def _create_interface(project_service):
        """界面实现：图像质检只有 QML 一版（旧 QWidget 页已移除）。"""
        from .interfaces.quality_qml_page import QualityQmlPage
        return QualityQmlPage(project_service)

    def on_load(self, ctx: PluginContext):
        from core.event_bus import StateType

        self.interface = self._create_interface(ctx.project_service)
        # service 发布 quality.scan_completed 需要事件总线
        self.interface.quality_service.set_event_bus(ctx.event_bus)

        # 1. 先注册领域服务：scope="agent" 的 action 对 Agent 可见
        ctx.register_service(self.interface.quality_service, prefix="quality")

        # 2. 在 register_interface 之前注册同名域知识段，
        #    避免自动聚合生成英文标题（自动逻辑遇到已存在 section_id 会跳过）
        ctx.register_prompt_section(
            section_id="quality.quality",
            title="图像质检操作",
            description="图像质检 action 的使用方式",
            content=(
                "## 图像质检操作\n\n"
                "### quality.check_image\n"
                "检查单张图片的模糊、曝光、分辨率，返回 score/verdict/issues。\n\n"
                "### quality.scan_project\n"
                "扫描项目 images/ 目录并生成报告。only 可取 all/fail/warn/pass；"
                "limit=0 时按配置上限截断，返回 summary.truncated 表示是否截断。\n\n"
                "### quality.get_last_report\n"
                "读取最近一次扫描报告，用于在同一轮对话中继续分析。"
            ),
            category="guide",
            keywords=["质检", "模糊", "曝光", "分辨率", "清晰度"],
            scenes=["quality_check"],
            priority=7,
        )
        ctx.register_prompt_section(
            section_id="quality.metrics",
            title="图像质检指标与评分",
            description="Laplacian 方差、亮度、分辨率与评分公式",
            content=(
                "## 指标定义\n\n"
                "- laplacian_var：灰度图 Laplacian 方差，越大越清晰；"
                "低于 blur_threshold 记 blur。\n"
                "- brightness：灰度均值；低于 brightness_min 记 dark，"
                "高于 brightness_max 记 bright。\n"
                "- 分辨率：width/height 低于 min_width/min_height 记 low_resolution。\n\n"
                "## 评分\n\n"
                "score = 100 × (0.55×清晰度比 + 0.25×曝光比 + 0.20×分辨率比)。\n"
                "verdict：score<60 为 fail，60-80 为 warn，≥80 为 pass。\n\n"
                "## 注意\n\n"
                "纯色、低对比度图片的 Laplacian 方差天然偏低，可能被误判为模糊，"
                "需要结合业务确认，不要直接建议删除。"
            ),
            category="concept",
            keywords=["Laplacian", "方差", "评分", "阈值"],
            scenes=["quality_check"],
            priority=6,
        )

        # 3. 注册界面：自动注册 scope="ui" 的 action，并挂到导航栏
        ctx.register_interface(self.interface, "SEARCH", "图像质检", order=4)

        # 4. 插件设置由 config.json 的 schema 自动生成配置页（设置 → 插件管理 → 图像质检 配置）。
        #    阈值这类表单不需要自定义界面，因此不再有单独的配置卡片。

        # 5. 统一状态事件订阅（事件驱动刷新）
        self._handlers = {
            StateType.PROJECT_SELECTED: self.on_project_changed,
            StateType.PROJECTS_CHANGED: self.on_projects_changed,
            "quality.scan_completed": self.on_scan_completed,
        }
        ctx.register_state_handlers(self._handlers)

    def on_unload(self, ctx: PluginContext):
        ctx.unregister_state_handlers(self._handlers)
        ctx.remove_interface(self.interface)
        self.interface = None

    def on_project_changed(self, project_info):
        if hasattr(self.interface, "set_project"):
            self.interface.set_project(project_info)

    def on_projects_changed(self, _data):
        if hasattr(self.interface, "refresh_project_list"):
            self.interface.refresh_project_list()

    def on_scan_completed(self, report):
        """service 发布 quality.scan_completed 后，驱动界面刷新。"""
        if hasattr(self.interface, "on_scan_completed"):
            self.interface.on_scan_completed(report)
