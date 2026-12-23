# SPDX-License-Identifier: MIT
"""HelloInterface — 最小界面示例。

objectName 必须以 Interface 结尾：
register_interface 会据此生成 action 前缀（HelloInterface → hello）。
"""

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout
from core.common.widgets.compat import (
    FIF as FluentIcon, BodyLabel, InfoBar, LineEdit, PrimaryPushButton)

from core.common.action_registry import action
from core.common.widgets.base import Interface

from ..services.hello_service import HelloService


class HelloInterface(Interface):
    def __init__(self, project_service=None, parent=None):
        super().__init__("HelloInterface", parent)
        self.hello_service = HelloService()
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 20, 30, 30)
        layout.setSpacing(12)

        layout.addWidget(BodyLabel("这是插件开发教程的最小示例：一个 service action + 一个 UI 包装 action。"))

        row = QHBoxLayout()
        self.name_edit = LineEdit()
        self.name_edit.setPlaceholderText("输入名字，默认 World")
        self.name_edit.setFixedWidth(240)
        row.addWidget(self.name_edit)

        self.run_btn = PrimaryPushButton(FluentIcon.PLAY, "运行示例 Action")
        self.run_btn.clicked.connect(lambda: self.say_ui())
        row.addWidget(self.run_btn)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()

    @action(
        "hello.say_ui",
        description="UI 包装：读取输入框名字并调用 hello.say，结果用 InfoBar 提示。",
        category="示例",
        params={"name": {"type": "str", "description": "问候对象，留空则读取输入框"}},
        scope="ui",
    )
    def say_ui(self, name=""):
        if not name:
            name = self.name_edit.text().strip() or "World"
        result = self.hello_service.say(name)
        if result["status"] == "success":
            InfoBar.success("Hello", result["message"], parent=self)
        else:
            InfoBar.error("Hello", result["message"], parent=self)
        return result
