# SPDX-License-Identifier: MIT
"""动作元信息查询服务。

给 agent 与自动化测试界面共用的两个入口：

- `action.search(query, limit)` 按自然语言检索动作（按钮/工具）
- `action.describe(name)` 返回单个动作的完整描述（参数、默认值、枚举、示例）

数据源是 `ActionRegistry`，因此任何插件注册的 action 自动可见。
"""

import re
from typing import Any, Dict, List

from core.common.action_registry import ActionRegistry, action

_SPLIT_RE = re.compile(r"[\s,，。;；/\\|、:：()（）\[\]\-]+")


def _terms(text: str) -> List[str]:
    """把查询切成检索词；长词额外补 2-gram，便于中文子串命中。"""
    out: List[str] = []
    for token in _SPLIT_RE.split((text or "").lower()):
        token = token.strip()
        if not token:
            continue
        out.append(token)
        if len(token) >= 4:
            out.extend(token[i:i + 2] for i in range(len(token) - 1))
    return list(dict.fromkeys(out))


class ActionQueryService:
    """动作检索与详解（scope=agent，只读）。"""

    def __init__(self, main_window=None):
        self._main_window = main_window

    # ── 查询 ────────────────────────────────────────────────

    @action("action.search",
            description="按自然语言检索软件里的动作（按钮/工具/参数），返回动作名与作用",
            category="动作", scope="agent", read_only=True,
            params={
                "query": {"type": "str", "required": True,
                          "description": "要找的操作，如 导出、智能标注、切换模型"},
                "limit": {"type": "int", "default": 10, "description": "返回条数上限"},
            })
    def search(self, query: str = "", limit: int = 10) -> Dict[str, Any]:
        registry = ActionRegistry.instance()
        query = (query or "").strip()
        terms = _terms(query)
        scored = []
        for meta in registry.list_actions():
            name = meta.name or ""
            desc = meta.description or ""
            category = meta.category or ""
            # 参数名与参数说明也参与检索：用户常按"要填什么"找动作
            param_names = " ".join((meta.params or {}).keys()).lower()
            param_desc = " ".join(
                str(value.get("description", "")) if isinstance(value, dict) else str(value)
                for value in (meta.params or {}).values()).lower()
            score = 0
            if not terms:
                score = 1
            for term in terms:
                if term in name.lower():
                    score += 6
                if term in desc.lower():
                    score += 3
                if term in param_names:
                    score += 2
                if term in param_desc:
                    score += 2
                if term in category.lower():
                    score += 1
            if score <= 0:
                continue
            scored.append((score, name, desc, category, meta.scope,
                            meta.plugin or "core"))
        scored.sort(key=lambda item: (-item[0], item[1]))
        try:
            limit = max(1, min(int(limit or 10), 50))
        except (TypeError, ValueError):
            limit = 10
        from core.common import action_groups

        items = []
        for score, name, desc, category, scope, plugin in scored[:limit]:
            items.append({"name": name, "title": (desc or name)[:60],
                          "category": category, "scope": scope, "score": score,
                          "plugin": plugin,
                          "plugin_label": action_groups.plugin_display(plugin)})
        return {"status": "ok", "query": query, "count": len(items), "items": items}

    @action("action.describe",
            description="查看某个动作的完整说明：作用、参数类型、可选值、默认值与调用示例",
            category="动作", scope="agent", read_only=True,
            params={
                "name": {"type": "str", "required": True,
                         "description": "动作名（可用 action.search 查）"},
            })
    def describe(self, name: str = "") -> Dict[str, Any]:
        registry = ActionRegistry.instance()
        info = registry.describe_action((name or "").strip())
        if not info:
            return {"status": "error",
                    "message": "未找到动作 %r；可用 action.search 先检索" % name}
        for param_name, spec in (info.get("params") or {}).items():
            dynamic = spec.get("dynamic_enum")
            if dynamic and not spec.get("enum"):
                values = self._resolve_dynamic_enum(dynamic)
                if values:
                    spec["enum"] = values
        info["status"] = "ok"
        return info

    @action("action.categories",
            description="列出软件里动作的分组及每组数量；默认按插件分组（group_by=section 细分到插件内子域）",
            category="动作", scope="agent", read_only=True,
            params={
                "group_by": {"type": "str", "default": "plugin",
                             "enum": ["plugin", "section"],
                             "description": "plugin=按插件分组；section=按插件内的子域小节分组"},
            })
    def categories(self, group_by: str = "plugin") -> Dict[str, Any]:
        from core.common import action_groups

        registry = ActionRegistry.instance()
        by_section = (group_by or "plugin") == "section"
        counts: Dict[Any, int] = {}
        for meta in registry.list_actions():
            pid, label, section = action_groups.resolve(meta)
            key = (pid, section) if by_section else (pid, "")
            counts[key] = counts.get(key, 0) + 1
        items = []
        for (pid, section), value in counts.items():
            item = {"plugin": pid, "label": action_groups.plugin_display(pid),
                    "count": value}
            if by_section:
                item["section"] = section
            items.append(item)
        order = {pid: index for index, pid in enumerate(action_groups.PLUGIN_ORDER)}
        items.sort(key=lambda it: (order.get(it["plugin"], 99), -it["count"], it.get("section", "")))
        return {"status": "ok", "group_by": "section" if by_section else "plugin",
                "count": len(items), "items": items}

    # ── 动态枚举 ────────────────────────────────────────────

    def _resolve_dynamic_enum(self, kind: str) -> List[str]:
        if kind != "switch_to_targets" or self._main_window is None:
            return []
        try:
            from core.agent.dynamic_tool_manager import INTERFACE_SHORT_NAMES
        except Exception:  # noqa: BLE001
            INTERFACE_SHORT_NAMES = {}
        targets: List[str] = []
        try:
            for _widget, (_icon, _text, _order, route_key) in \
                    self._main_window._plugin_interfaces.items():
                if route_key not in targets:
                    targets.append(route_key)
                short = INTERFACE_SHORT_NAMES.get(route_key)
                if short and short not in targets:
                    targets.append(short)
        except Exception:  # noqa: BLE001
            return []
        return targets
