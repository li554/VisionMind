# SPDX-License-Identifier: AGPL-3.0-or-later
from core.plugin_manager import IPlugin, PluginContext


class HelloDemoPlugin(IPlugin):
    @staticmethod
    def plugin_id(): return "hello_demo"

    @staticmethod
    def plugin_name(): return "Hello 示例"

    @staticmethod
    def plugin_icon(): return "PEOPLE"

    @staticmethod
    def dependencies(): return ["dashboard"]

    def on_load(self, ctx: PluginContext):
        from .interfaces.hello_interface import HelloInterface

        self.interface = HelloInterface(ctx.project_service)
        # 先注册 service（Agent 能力），再注册 interface（UI action + 导航页）
        ctx.register_service(self.interface.hello_service, prefix="hello")
        ctx.register_interface(self.interface, "PEOPLE", "Hello 示例", order=90)

    def on_unload(self, ctx: PluginContext):
        ctx.remove_interface(self.interface)
        self.interface = None
