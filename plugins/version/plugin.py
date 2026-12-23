# SPDX-License-Identifier: MIT
from core.plugin_manager import IPlugin, PluginContext

class VersionPlugin(IPlugin):
    @staticmethod
    def plugin_id(): return "version"
    @staticmethod
    def plugin_name(): return "版本管理"
    @staticmethod
    def plugin_icon(): return "HISTORY"
    @staticmethod
    def dependencies(): return ["dashboard"]

    @staticmethod
    def _create_interface(project_service):
        """版本管理页：外观在 QML 里，动作在 version_actions 里（QWidget 版已删除）。"""
        from .interfaces.version_qml_page import VersionQmlPage
        return VersionQmlPage(project_service, None)

    def on_load(self, ctx):
        from core.event_bus import StateType
        self.interface = self._create_interface(ctx.project_service)

        # 先注册 service，让 @action(scope="agent") 优先注册
        ctx.register_service(self.interface.version_service, prefix="version")
        ctx.register_interface(self.interface, "HISTORY", "版本管理", order=3)
        # 插件设置由 config.json 的 schema 自动生成配置页（设置 → 插件管理 → 版本管理 配置），
        # 不再额外注册手写卡片，避免同一批设置出现两个页面。

        # 声明响应的统一状态事件（核心 StateRouter 统一分发）
        self._handlers = {
            StateType.PROJECT_SELECTED:  self.on_project_changed,
            StateType.PROJECTS_CHANGED:  self.on_projects_changed,
        }
        ctx.register_state_handlers(self._handlers)

    def on_unload(self, ctx):
        ctx.unregister_state_handlers(self._handlers)
        ctx.remove_interface(self.interface)
        self.interface = None
    def on_project_changed(self, project_info):
        if hasattr(self.interface, 'set_project'):
            self.interface.set_project(project_info)
    def on_projects_changed(self, data):
        """订阅 dashboard:projects_changed：刷新项目下拉列表。"""
        try:
            if hasattr(self.interface, 'refresh_project_list'):
                self.interface.refresh_project_list()
        except Exception as e:
            print(f"[VersionPlugin] 刷新项目列表失败: {e}")
