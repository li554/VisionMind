# SPDX-License-Identifier: MIT
"""示例插件贡献的 Agent 命令实现。"""


def describe():
    """返回内置 + 插件贡献的模型 id 列表。"""
    from core.backend import model_catalog
    ids = [m.get("id") for m in model_catalog.snapshot().get("models", [])]
    return {"count": len(ids), "models": ids}
