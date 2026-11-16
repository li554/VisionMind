# SPDX-License-Identifier: AGPL-3.0-or-later
"""HelloService — 最小领域服务示例。

Service 层只做纯数据操作，不导入任何 Qt 组件。
"""

from datetime import datetime

from core.common.action_registry import action


class HelloService:
    @action(
        "hello.say",
        description=(
            "返回一条问候语，用于验证插件 action 是否注册成功。\n"
            "- name：问候对象，默认 World\n"
            "- 返回 {status, message, time}"
        ),
        category="示例",
        params={"name": {"type": "str", "description": "问候对象，默认 World"}},
        scope="agent",
        read_only=True,
    )
    def say(self, name="World"):
        name = (name or "World").strip() or "World"
        if len(name) > 32:
            return {"status": "error", "message": "name 长度不能超过 32 个字符"}
        return {
            "status": "success",
            "message": f"Hello, {name}!",
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
