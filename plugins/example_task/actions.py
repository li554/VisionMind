# SPDX-License-Identifier: MIT
"""示例插件贡献的 Agent 命令实现。"""


def list_tasks():
    """返回所有已注册任务类型的摘要。"""
    from core.common.task_registry import task_registry
    return [
        {"id": t.id, "name": t.name, "owner": t.owner, "defaultExport": t.default_export}
        for t in task_registry.all()
    ]
