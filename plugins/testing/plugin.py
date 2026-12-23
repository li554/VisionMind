# SPDX-License-Identifier: MIT
"""自动化测试插件：把内置测试引擎（core/common/test_engine.py）做成可编辑、可录制、可回放的界面。

本插件不注册任何贡献点，界面与录制/回放入口全部在 on_load 里命令式注册。
"""

from core.plugin_manager import IPlugin, PluginContext


class TestingPlugin(IPlugin):
    @staticmethod
    def plugin_id():
        return "testing"

    @staticmethod
    def plugin_name():
        return "自动化测试"

    @staticmethod
    def plugin_icon():
        return "TEST"

    @staticmethod
    def dependencies():
        return []

    def on_load(self, ctx: PluginContext):
        from .interfaces.test_interface import TestInterface

        self.interface = TestInterface(ctx.main_window)
        # 页面 objectName 决定 action 前缀（TestingInterface -> testing.*）
        self.interface.setObjectName("TestingInterface")
        ctx.register_interface(self.interface, "TEST", "自动化测试", order=11)
        self.interface.refresh_toolbox()

    def on_unload(self, ctx: PluginContext):
        if getattr(self, "interface", None) is not None:
            ctx.remove_interface(self.interface)
        self.interface = None
