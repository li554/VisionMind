# SPDX-License-Identifier: MIT
"""工具暴露策略 — 「全量优先 + 超阈值自动分层」的唯一实现。

设计要点
--------
1. **全量优先**：工具总数 ≤ ``tool_expose_all_max``（默认 110）时，把全部 scope=agent
   工具放进本轮工具列表；未激活工具用精简 schema（一句话用途 + 参数名/类型/枚举），
   在 token 成本可控的前提下做到 100% 可见，不再依赖人工分类词表。
2. **超阈值分层**：工具更多时，只暴露「已激活工具 + 当前界面各分类入口工具 + 检索
   top-K」的精简 schema；系统提示词追加全量能力目录兜底，模型可对任意工具
   ``activate_tools`` 升级为完整说明（下一轮生效）。
3. **已激活工具**（本任务内调用过或显式激活过）始终给完整 schema、置顶、不参与
   数量/token 裁剪；`DynamicToolManager.activation_version` 变化后在轮次边界重建。
4. 检索（``core.agent.tool_index.CapabilityIndex``）只用于**排序**与预算裁剪兜底，
   不决定工具是否存在/可见。

旧的「分类关键词 + RuleScorer + 固定窗口」策略已移除；历史配置里的 ``lru`` /
``lru@N`` 会被当作 ``auto`` 的兼容别名（忽略参数）。
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# 策略注册表
# ---------------------------------------------------------------------------

_STRATEGY_REGISTRY: Dict[str, type] = {}


def register_strategy(cls: type) -> type:
    """装饰器：登记一个 ToolStrategy 子类到注册表（按 cls.name）。"""
    _STRATEGY_REGISTRY[cls.name] = cls
    return cls


def lookup_strategy(name: str) -> Optional[type]:
    """按名称查策略类；未注册返回 None。"""
    return _STRATEGY_REGISTRY.get(name)


def list_strategies() -> List[str]:
    """返回所有已注册策略名（稳定排序）。"""
    return sorted(_STRATEGY_REGISTRY.keys())


# ---------------------------------------------------------------------------
# 结果判定工具（与 builtin_actions._parse_session 的失败口径对齐）
# ---------------------------------------------------------------------------

_JSON_STATUS_ERROR_1 = '"status": "error"'
_JSON_STATUS_ERROR_2 = '"status":"error"'


def is_result_error(content: str) -> bool:
    """判断工具结果文本是否为「错误/失败」（❌/Error/中文错误前缀/JSON status=error）。"""
    if not content:
        return False
    s = content.lstrip()
    if s.startswith("❌") or s.startswith("Error") or s.startswith("错误"):
        return True
    head = s[:600]
    return _JSON_STATUS_ERROR_1 in head or _JSON_STATUS_ERROR_2 in head


# 访问/调用层面的失败标记，用于「工具命中率」判定（正确访问 + 正确调用才算命中）
_ACCESS_OR_CALL_FAILURES = (
    ("unknown_tool", "unknown tool"),
    ("not_registered", "未注册"),
    ("bad_arguments", "bad arguments"),
    ("execution_error", "Error executing"),
    ("execution_error", "执行失败"),
    ("not_found", "not found"),
)


def classify_tool_hit(result: str, fallback_ok: bool = True):
    """逐次判定一次工具调用的命中情况（正确访问且正确调用才算命中）。

    业务逻辑错误（如「已达最后一张图」）不算调用错误，仍视为命中。
    返回 ``(hit: bool, reason: str)``。
    """
    if not result:
        return bool(fallback_ok), "ok" if fallback_ok else "no_result"
    for reason, marker in _ACCESS_OR_CALL_FAILURES:
        if marker.lower() in result.lower():
            return False, reason
    return True, "ok"


# ---------------------------------------------------------------------------
# 策略抽象接口
# ---------------------------------------------------------------------------


class ToolStrategy(ABC):
    """工具暴露策略抽象接口：build_tools 返回本轮工具列表。"""

    name: str = ""

    def __init__(self, manager: Any):
        self.manager = manager

    @property
    def label(self) -> str:
        """策略展示标签（供基准报告/调试窗口显示）。"""
        return self.name

    @abstractmethod
    def build_tools(self, core_tools: List[Any], user_input: str = "",
                    current_interface: str = "", recent_categories: Optional[list] = None) -> List[Any]:
        """返回本轮应暴露给 Agent 的工具列表（含 core_tools）。"""

    def on_round_end(self, messages: List[dict]) -> bool:
        """每轮结束回调；返回 True 表示需要重建工具集（由宿主负责刷新）。"""
        return False


# ---------------------------------------------------------------------------
# 唯一内置策略：auto（全量优先 + 超阈值分层）
# ---------------------------------------------------------------------------


@register_strategy
class AutoExposureStrategy(ToolStrategy):
    """全量优先 + 超阈值自动分层的工具暴露策略。"""

    name = "auto"

    #: 非激活工具数量上限（分层模式；受 token 预算二次约束）
    DEFAULT_MAX_TOOL_COUNT = 64
    #: 工具 schema 的 token 预算（core.json 的 tool_max_tokens 可覆盖）
    DEFAULT_TOOL_TOKEN_BUDGET = 12000
    #: 全量暴露的工具数上限（core.json 的 tool_expose_all_max 可覆盖）
    DEFAULT_EXPOSE_ALL_MAX = 110

    def __init__(self, manager: Any):
        super().__init__(manager)
        self.last_exposure_stats: Dict[str, Any] = {}
        self._last_activation_version = -1

    @property
    def label(self) -> str:
        mode = (self.last_exposure_stats or {}).get("mode")
        return f"auto@{mode}" if mode else self.name

    # ---- 配置读取 --------------------------------------------------------

    def _expose_all_enabled(self) -> bool:
        try:
            from core.common.settings import settings
            val = settings.get("tool_expose_all", None)
            if val is None or val == "":
                return True
            return str(val).strip().lower() not in ("false", "0", "关闭", "no")
        except Exception:
            return True

    def _expose_all_max(self) -> int:
        try:
            from core.common.settings import settings
            val = settings.get("tool_expose_all_max", None)
            if val is None or val == "":
                return self.DEFAULT_EXPOSE_ALL_MAX
            return max(0, int(val))
        except Exception:
            return self.DEFAULT_EXPOSE_ALL_MAX

    def _tool_max_count(self) -> int:
        try:
            from core.common.settings import settings
            val = settings.get("tool_max_count", None)
            if val not in (None, ""):
                return max(4, int(val))
        except Exception:
            pass
        return self.DEFAULT_MAX_TOOL_COUNT

    def _tool_token_budget(self) -> int:
        try:
            from core.common.settings import settings
            val = settings.get("tool_max_tokens", None)
            if val not in (None, ""):
                return max(2000, int(val))
        except Exception:
            pass
        return self.DEFAULT_TOOL_TOKEN_BUDGET

    # ---- 激活队列 --------------------------------------------------------

    # 界面知识入口：这些工具让 agent 能回答“某功能在哪 / 按钮叫什么 / 快捷键是什么”，
    # 一旦被分层暴露裁掉，agent 就会凭印象编造页面名和工具名（L4 知识问答实测如此）。
    # 它们必须随首轮工具集一起常驻，不靠 agent 自己 search → activate_tools 自救。
    KNOWLEDGE_TOOL_PREFIXES = ("ui.",)
    KNOWLEDGE_TOOL_NAMES = ("action.search", "action.describe", "action.categories")

    def _knowledge_tool_names(self, index) -> List[str]:
        """返回常驻的界面知识工具（full_name，已按 index 实际存在性过滤）。

        这里必须返回 full_name：`ui.search` 与 `action.search` 去前缀后都叫 `search`，
        用 display_name 取工具会拿到首见者（多半是 action.search），界面知识入口就丢了。
        """
        names: List[str] = []
        try:
            entries = index.entries()
        except Exception:
            return names
        for entry in entries:
            full_name = getattr(entry, "full_name", "") or ""
            if not full_name:
                continue
            if full_name.startswith(self.KNOWLEDGE_TOOL_PREFIXES) or full_name in self.KNOWLEDGE_TOOL_NAMES:
                if full_name not in names:
                    names.append(full_name)
        return names


    def _activation_names(self) -> List[str]:
        """已激活工具（最近使用优先），转为 display_name。"""
        names: List[str] = []
        try:
            raw = list(self.manager.get_activated_tool_names())
        except Exception:
            raw = []
        for full_name in reversed(raw):
            short = full_name.split(".", 1)[1] if "." in full_name else full_name
            if short and short not in names:
                names.append(short)
        return names

    def _activation_version(self) -> int:
        try:
            return int(self.manager.activation_version())
        except Exception:
            return 0

    # ---- schema 精简 -----------------------------------------------------

    @staticmethod
    def _compact_description(description: str, limit: int = 64) -> str:
        """把工具描述压成「一句话用途」（完整说明通过 activate_tools 按需加载）。"""
        text = (description or "").replace("\n", " ").strip()
        text = text.split(" - ")[0].split("\\n-")[0].strip()
        for sep in ("。", "；", ";"):
            idx = text.find(sep)
            if 0 < idx <= limit:
                text = text[:idx]
                break
        if len(text) > limit:
            text = text[: limit - 1] + "…"
        return text

    @staticmethod
    def _compact_schema(schema: dict) -> dict:
        """精简参数 schema：保留类型/枚举/必填，去掉冗长的参数描述。"""
        compact = {"type": schema.get("type", "object"),
                   "properties": {},
                   "required": schema.get("required", [])}
        for name, prop in (schema.get("properties") or {}).items():
            if not isinstance(prop, dict):
                compact["properties"][name] = prop
                continue
            kept = {k: v for k, v in prop.items() if k in ("type", "enum", "items")}
            compact["properties"][name] = kept or {"type": "string"}
        return compact

    # ---- 调度主流程 ------------------------------------------------------

    def build_tools(self, core_tools, user_input="", current_interface="",
                    recent_categories=None):
        """构建本轮工具列表。

        - 全量模式：全部工具（未激活用精简 schema；已激活用完整 schema 并置顶）
        - 分层模式：已激活 + 界面分类入口 + 检索 top-K，其余由系统提示词目录兜底
        """
        import types

        from core.agent.tool_index import CapabilityIndex, tokenize
        from core.agent.tools.action_tool import ActionTool
        from core.agent.token_budget import estimate_tools_tokens
        from core.common.action_registry import ActionRegistry

        m = self.manager
        registry = ActionRegistry.instance()
        index = CapabilityIndex.instance().ensure(registry)

        if not current_interface:
            current_interface = m.get_current_interface()
        recent_categories = list(recent_categories or [])
        interface_categories = set(m.get_interface_categories(current_interface))

        # 工具名 = display_name（去插件前缀）；重名时必须用 full_name，
        # 否则 `ui.search` 会被同名的 `action.search` 顶掉，模型拿到的是另一个工具。
        from collections import Counter
        all_entries = list(index.entries())
        name_counts = Counter(entry.display_name for entry in all_entries)
        full_by_display = {}
        for entry in all_entries:
            full_by_display.setdefault(entry.display_name, []).append(entry.full_name)

        pinned_full: List[str] = []
        for display in self._activation_names():
            for full_name in full_by_display.get(display, []):
                if full_name not in pinned_full:
                    pinned_full.append(full_name)
        for knowledge_name in self._knowledge_tool_names(index):
            if knowledge_name not in pinned_full:
                pinned_full.append(knowledge_name)
        pinned_set = set(pinned_full)
        pinned_displays = {entry.display_name for entry in all_entries
                           if entry.full_name in pinned_set}

        query_parts = [user_input or ""]
        if current_interface:
            query_parts.append(current_interface)
        query_parts.extend(str(c) for c in recent_categories)
        query = " ".join(p for p in query_parts if p)

        token_budget = self._tool_token_budget()
        catalog_size = len(index.entries())
        expose_all_max = self._expose_all_max()
        expose_all = self._expose_all_enabled() and (
            expose_all_max <= 0 or catalog_size <= expose_all_max)
        max_count = catalog_size if expose_all else self._tool_max_count()

        ranked = index.search(query, limit=0, boost_categories=interface_categories,
                              pinned=pinned_displays | pinned_set)
        pinned_entries = [entry for entry in all_entries if entry.full_name in pinned_set]
        pinned_name_set = {e.display_name for e in pinned_entries}
        ordered: List[Any] = [(e, 1000.0) for e in pinned_entries]

        # 分层模式：当前界面对应分类各保留一个「入口工具」，避免检索漏掉整类能力
        if not expose_all:
            category_entry = {}
            for entry, score in ranked:
                if entry.category and entry.category not in category_entry:
                    category_entry[entry.category] = (entry, score)
            for entry, score in category_entry.values():
                if entry.display_name not in pinned_name_set:
                    ordered.append((entry, score))
                    pinned_name_set.add(entry.display_name)
        ordered.extend((e, s) for e, s in ranked if e.display_name not in pinned_name_set)
        if expose_all:
            # 检索未覆盖（分数为 0）的工具也全部纳入，保证 100% 可见
            seen = {e.display_name for e, _ in ordered}
            ordered.extend((e, 0.0) for e in index.entries() if e.display_name not in seen)

        action_tools = []
        dropped: List[str] = []
        used_tokens = 0
        selected_non_pinned = 0
        for entry, _score in ordered:
            is_pinned = entry.full_name in pinned_set
            if not expose_all and not is_pinned and selected_non_pinned >= max_count:
                dropped.append(entry.display_name)
                continue
            meta = registry.get_meta(entry.full_name)
            if meta is None:
                meta = types.SimpleNamespace(params=entry.params)
            schema = m._build_params_schema(meta, registry)
            if is_pinned:
                description = entry.description
            else:
                description = self._compact_description(entry.description)
                schema = self._compact_schema(schema)
            # 重名时用 full_name（点换成下划线，兼容 OpenAI 工具名规范 [a-zA-Z0-9_-]）
            tool_name = entry.display_name if name_counts.get(entry.display_name, 0) <= 1 \
                else entry.full_name.replace(".", "_")
            tool = ActionTool(
                action_name=entry.full_name,
                display_name=tool_name,
                description=description,
                parameters_schema=schema,
                confirmer=getattr(self.manager, "action_confirmer", None),
            )
            try:
                cost = estimate_tools_tokens([tool])
            except Exception:
                cost = entry.est_tokens
            if not is_pinned and used_tokens + cost > token_budget:
                dropped.append(entry.display_name)
                continue
            action_tools.append(tool)
            used_tokens += cost
            if not is_pinned:
                selected_non_pinned += 1

        self.last_exposure_stats = {
            "mode": "full" if expose_all else "tiered",
            "expose_all_max": expose_all_max,
            "catalog": catalog_size,
            "exposed": len(action_tools),
            "coverage": round(len(action_tools) / catalog_size, 4) if catalog_size else 1.0,
            "pinned": len(pinned_entries),
            "pinned_names": [e.display_name for e in pinned_entries],
            "dropped": len(dropped),
            "dropped_names": dropped,
            "tool_tokens": used_tokens,
            "tool_token_budget": token_budget,
            "max_count": max_count,
            "query_terms": sorted(set(tokenize(query)))[:24],
            "retrieval_top": [e.display_name for e, _ in ranked[:12]],
            "exposed_names": [t.name for t in action_tools],
        }
        self._last_activation_version = self._activation_version()
        mode_text = "全量" if expose_all else "分层"
        print(f"[ToolStrategy] {mode_text}暴露: catalog={catalog_size} "
              f"exposed={len(action_tools)} (coverage {self.last_exposure_stats['coverage']:.0%}) "
              f"pinned={len(pinned_entries)} dropped={len(dropped)} "
              f"tokens≈{used_tokens}/{token_budget} "
              f"top={[e.display_name for e, _ in ranked[:6]]}")
        return list(core_tools or []) + action_tools

    def on_round_end(self, messages):
        """激活队列变化（activate_tools / fallback 调用新工具）后重建工具集。

        这样激活的工具在「下一轮」从精简 schema 升级为完整参数说明并置顶。
        """
        return self._activation_version() != getattr(self, "_last_activation_version", -1)

    def exposure_status_text(self) -> str:
        """暴露状态多行文本（调试窗口显示用）。"""
        s = self.last_exposure_stats
        if not s:
            return "== 工具暴露状态 ==\n(尚未构建过工具集，暂无效统计数据)"
        lines = [
            "== 工具暴露状态 ==",
            f"策略: {self.label}   （全量阈值 tool_expose_all_max={s.get('expose_all_max')}）",
            f"工具总数: {s.get('catalog')}  →  本轮暴露: {s.get('exposed')}"
            f"  (覆盖率 {s.get('coverage', 0):.1%})",
            f"每轮 schema token: {s.get('tool_tokens')}/{s.get('tool_token_budget')}",
            f"已激活工具: {', '.join((s.get('pinned_names') or [])[:12]) or '无'}",
            f"检索 top: {', '.join((s.get('retrieval_top') or [])[:8]) or '无'}",
        ]
        if s.get("mode") == "tiered":
            lines.append(f"分层模式: 单轮最多 {s.get('max_count')} 个未激活工具；"
                         f"其余由系统提示词全量目录兜底")
            if s.get("dropped"):
                lines.append(f"本轮未暴露（可从目录激活）: {len(s['dropped'])} 个")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 策略规格解析 / 工厂
# ---------------------------------------------------------------------------

#: 历史策略名 → 现行策略（兼容旧配置/基准脚本；参数被忽略）
_LEGACY_ALIASES = {
    "lru": "auto",
    "lru_window": "auto",
    "full": "auto",
    "full_sorted": "auto",
    "compact": "auto",
    "search_only": "auto",
    "rag": "auto",
}


def strategy_base_name(spec: str) -> str:
    """取策略规格的注册名（``auto@tiered`` → ``auto``）。"""
    text = (spec or "").strip()
    return text.split("@", 1)[0].strip() or AutoExposureStrategy.name


def parse_strategy_spec(spec: str) -> tuple:
    """解析策略规格：``auto`` / ``auto@full`` / ``lru@16``（兼容，参数忽略）。

    返回 ``(base_name, params_dict)``。参数仅作为展示/兼容保留，现行策略不使用。
    """
    text = (spec or "").strip()
    if not text:
        return AutoExposureStrategy.name, {}
    base, _, raw_params = text.partition("@")
    params: Dict[str, Any] = {}
    for item in (raw_params or "").split(","):
        item = item.strip()
        if not item or "=" not in item:
            continue
        key, _, val = item.partition("=")
        val = val.strip()
        try:
            params[key.strip()] = int(val)
        except ValueError:
            params[key.strip()] = val
    return base.strip() or AutoExposureStrategy.name, params


def create_strategy(spec: str, manager: Any) -> ToolStrategy:
    """按规格创建策略实例；``lru``/``lru@N`` 等旧名自动映射到 ``auto``。"""
    base, params = parse_strategy_spec(spec)
    canonical = _LEGACY_ALIASES.get(base, base)
    if canonical == AutoExposureStrategy.name:
        if base != AutoExposureStrategy.name:
            print(f"[ToolStrategy] 旧策略名 '{spec}' 已废弃，使用 'auto'（参数忽略）")
        return AutoExposureStrategy(manager)
    cls = lookup_strategy(canonical)
    if cls is None:
        raise ValueError(f"未知工具策略: {spec!r}（可用: {', '.join(list_strategies())}）")
    return cls(manager)
