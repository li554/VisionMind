# SPDX-License-Identifier: MIT
"""
系统提示词构建 — 动态生成 Agent 的系统提示词

PLUGIN.md 已重写为轻量版，作为基础提示词直接读取（不再含 {tool_list} 占位符）。
插件专属提示词通过 PromptManager 注册和注入。
模块维护 _is_dirty 标记，供外部模块（PromptManager、DynamicToolManager）
在工具/提示词变更时通知缓存失效。
"""

from pathlib import Path
from typing import List


_is_dirty = True  # 初始为 True，首次构建后置 False


def mark_dirty():
    """标记系统提示词缓存失效，下次构建需重新生成"""
    global _is_dirty
    _is_dirty = True


def is_dirty() -> bool:
    """返回当前是否为脏状态（需重新构建）"""
    return _is_dirty


def _get_prompt_md() -> str:
    """读取 PLUGIN.md 模板内容（宿主基础提示词）"""
    prompt_path = Path(__file__).parent.parent / "PLUGIN.md"
    return prompt_path.read_text(encoding="utf-8")


def _get_agents_md() -> str:
    """读取 Agent 基础提示词模板（core/PLUGIN.md）。"""
    return _get_prompt_md()


def _capability_catalog_enabled() -> bool:
    """是否注入全量能力目录（渐进披露的第二道兜底）。

    默认**关闭**：新的工具暴露策略默认把全部工具（精简 schema）直接放进工具列表，
    目录再加一遍会重复占用 token。只有在预算裁剪导致覆盖率 <100% 或人工开启时
    才建议打开（core.json 设 ``tool_catalog_enabled=true``）。
    """
    try:
        from core.common.settings import settings
        val = settings.get("tool_catalog_enabled", None)
        if val is None or val == "":
            return False
        return str(val).strip().lower() in ("true", "1", "打开", "yes")
    except Exception:
        return False


def _build_capability_catalog() -> str:
    """构建「全部可用工具目录」（按分类分组，名称 + 一句话用途）。"""
    if not _capability_catalog_enabled():
        return ""
    try:
        from core.agent.tool_index import CapabilityIndex
        from core.common.action_registry import ActionRegistry
        index = CapabilityIndex.instance().ensure(ActionRegistry.instance())
        return index.render_catalog()
    except Exception as e:
        print(f"[SystemPrompt] 构建能力目录失败（忽略）: {e}")
        return ""


def _build_ui_knowledge_rule() -> str:
    """界面知识查询纪律（固定段）。

    L4 知识问答实测：不写这段时，agent 面对“模型权重在哪管理 / 右栏快捷键是什么”
    会直接凭印象编造页面名和工具，或回答“平台不支持”，即使 ui.* 工具里有答案。
    这段把“先查再答”变成硬规则，且明确禁止编造。
    """
    return "\n".join([
        "## 界面知识查询纪律（必须遵守）",
        "",
        "回答“某个功能在哪里 / 怎么打开 / 按钮叫什么 / 快捷键是什么 / 页面上有什么”这类界面问题：",
        "",
        "1. **先查工具，再回答**：用 `ui.search` 检索界面元素（可按 `kind=nav|button|shortcut|dialog|panel` 过滤）；"
        "需要字段/控件清单时用 `ui.describe`（如 `ui.describe(\"dialog:添加自定义模型\")`）；"
        "确认有哪些页面用 `ui.list(kind=\"nav\")`；快捷键清单用 `ui.list(kind=\"shortcut\")`。",
        "2. **只依据工具返回作答**：页面名、按钮名、快捷键、入口位置都必须来自 `ui.*` / `action.*` 的返回文本；"
        "不要凭印象给出没有出现在结果里的页面名、工具名或键位。",
        "3. **查不到就说查不到**：检索结果里没有该元素时，直接说明“没有检索到，建议你在界面上确认”，不要编造答案。",
        "4. **给可照做的路径**：回答带上入口路径与关键控件名，例如“左侧导航栏 → 底部第 2 项「模型管理」→ 点「下载全部缺失」”。",
    ])


def build_system_prompt(tools) -> str:
    """
    构建完整的系统提示词。

    结构：PLUGIN.md 基础提示词 + 全量工具能力目录（渐进披露）+ 插件知识段。
    能力目录是「Agent 找不到工具」问题的根本兜底：无论本轮 schema 暴露了哪些工具，
    模型始终能看到系统里全部可调用能力，并在需要时直接调用或 activate_tools。

    Args:
        tools: 当前可用的 tool 列表（含 ActionTool 和 CoreCoder 基础工具）
    """
    global _is_dirty
    base_prompt = _get_prompt_md()
    catalog = _build_capability_catalog()

    from core.agent.prompt_manager import PromptManager
    plugin_prompt = PromptManager.instance().get_active_formatted()

    parts = [base_prompt, _build_ui_knowledge_rule()]
    if catalog:
        parts.append(catalog)
    if plugin_prompt:
        parts.append(plugin_prompt)
    result = "\n\n".join(parts)

    _is_dirty = False
    return result


def _build_category_overview(tools) -> str:
    """
    生成精简的工具分类概览（仅分类名 + 工具数量，非逐条工具描述）。

    遍历 tools，区分 ActionTool 和非 ActionTool：
      - ActionTool 通过 ActionRegistry 获取 meta.category 按分类分组计数；
      - 非 ActionTool 归入"基础工具"计数。
    返回格式示例：
        ## 工具分类概览（共 N 个工具）
        - 标注: 5 个工具
        - 画布: 3 个工具
        - 导航: 4 个工具
        ...
        使用 search_tools 查询具体工具名称和参数。

    本函数暂不被 build_system_prompt 调用（PLUGIN.md 中已有静态分类概览），
    保留供调试使用。

    Args:
        tools: 当前可用的 tool 列表

    Returns:
        分类概览文本
    """
    from core.agent.tools.action_tool import ActionTool
    from core.common.action_registry import ActionRegistry

    action_tools = []
    other_count = 0
    for t in tools:
        if isinstance(t, ActionTool):
            action_tools.append(t)
        else:
            other_count += 1

    registry = ActionRegistry.instance()
    category_counts = {}
    for t in action_tools:
        meta = registry.get_meta(t._action_name)
        cat = meta.category if meta else "其他"
        category_counts[cat] = category_counts.get(cat, 0) + 1

    total = len(action_tools) + other_count
    lines = [f"## 工具分类概览（共 {total} 个工具）"]
    for cat in sorted(category_counts.keys()):
        lines.append(f"- {cat}: {category_counts[cat]} 个工具")
    if other_count:
        lines.append(f"- 基础工具: {other_count} 个工具")
    lines.append("使用 search_tools 查询具体工具名称和参数。")

    return "\n".join(lines)
