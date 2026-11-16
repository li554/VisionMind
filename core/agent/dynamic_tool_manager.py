# SPDX-License-Identifier: AGPL-3.0-or-later
"""DynamicToolManager — Agent 工具暴露与激活队列管理。

职责：
1. 维护「已激活工具」LRU 队列（本任务内调用过/显式激活过的工具），并提供版本号
   供策略在轮次边界重建工具集（激活的工具下一轮获得完整 schema）；
2. 维护当前工具暴露策略（core/agent/tool_strategy.py，唯一实现 ``auto``：
   全量优先 + 超阈值分层）；
3. 提供当前界面 → 分类映射（用于检索加权与分层模式的分类入口工具）；
4. 提供全部 scope=agent 工具的兜底索引（未暴露工具也可被执行器调用）。

旧的「人工分类关键词 + RuleScorer + 固定窗口」过滤逻辑已移除。
"""

from collections import OrderedDict
from typing import List, Optional
from core.corecoder.tools import Tool


# 界面 objectName → 应额外关注/加权的 category（检索加权 + 分层模式分类入口）
INTERFACE_CATEGORIES = {
    "AnnotationInterface": ["标注", "画布", "自动标注", "录制", "视图"],
    "DashboardInterface": ["项目"],
    "VersionInterface": ["版本管理"],
    "ConfigInterface": ["配置"],
    "FlowInterface": ["流程配置"],
    "TrainingInterface": ["训练"],
    "InferenceInterface": ["推理"],
    "KachiInterface": ["尺寸测量"],
    "UnsupervisedTrainingInterface": ["无监督训练"],
    "TestInterface": ["测试"],
}

# 所有界面都暴露的全局 category
GLOBAL_CATEGORIES = ["导航", "基础控制", "循环控制", "流程控制", "断言", "计时器", "对话框交互", "输入模拟", "意图分析"]

# 所有分类的并集（调试窗口展示用）
ALL_CATEGORIES = sorted(set(GLOBAL_CATEGORIES + sum(INTERFACE_CATEGORIES.values(), []) + ["通用"]))

# switch_to 快捷名映射
INTERFACE_SHORT_NAMES = {
    "DashboardInterface": "dashboard",
    "AnnotationInterface": "annotation",
    "GenerationInterface": "generation",
    "TrainingInterface": "training",
    "InferenceInterface": "inference",
    "ConfigInterface": "config",
    "FlowInterface": "flow",
    "KachiInterface": "kachi",
    "VersionInterface": "version",
    "UnsupervisedTrainingInterface": "unsupervised",
    "TestInterface": "test_interface",
}

# 核心工具名称（始终可用，不参与工具暴露策略）
CORE_TOOL_NAMES = {"ask_user", "bash", "write_file", "get_state", "search_tools",
                   "activate_tools", "list_prompt_sections", "inject_prompt", "get_active_prompts",
                   "generate_doc", "read_doc", "list_docs", "open_doc", "run_script"}


class DynamicToolManager:
    """Agent 工具暴露与激活队列管理器"""

    def __init__(self, main_window=None):
        """
        Args:
            main_window: MainWindow 实例，用于获取当前界面和插件信息
        """
        self._main_window = main_window
        # LRU 工具激活队列：tool_name → token_count
        self._activated_tools: "OrderedDict[str, int]" = OrderedDict()
        # 当前工具暴露策略（唯一实现 auto：全量优先 + 超阈值分层）
        self._strategy = self._default_strategy()
        # 激活队列版本号：每次激活/使用/淘汰工具后 +1，策略在 on_round_end 据此重建
        # 工具集，使「activate_tools 激活的工具」下一轮真正获得完整参数 schema。
        self._activation_version = 0

    def _default_strategy(self):
        from core.agent.tool_strategy import create_strategy
        return create_strategy("auto", self)

    # ------------------------------------------------------------------
    # 工具调度策略开关
    # ------------------------------------------------------------------

    def set_strategy(self, name_or_strategy):
        """切换工具暴露策略（仅内置 ``auto``；旧名如 ``lru`` 作为兼容别名）。"""
        from core.agent.tool_strategy import create_strategy
        if isinstance(name_or_strategy, str):
            self._strategy = create_strategy(name_or_strategy, self)
        else:
            self._strategy = name_or_strategy
        print(f"[DynamicToolManager] 切换工具暴露策略: {self.strategy_name}")

    def get_strategy(self):
        """返回当前 ToolStrategy 实例。"""
        if self._strategy is None:
            self._strategy = self._default_strategy()
        return self._strategy

    def get_exposure_stats(self) -> dict:
        """当前策略最近一次构建的暴露统计（模式/覆盖/工具 token 等）。"""
        return dict(getattr(self.get_strategy(), "last_exposure_stats", None) or {})

    @property
    def strategy_name(self) -> str:
        """当前策略展示标签（如 auto@full / auto@tiered）。"""
        strategy = self.get_strategy()
        return (getattr(strategy, "label", None)
                or getattr(strategy, "name", "auto") or "auto")

    def set_main_window(self, main_window):
        """设置 MainWindow 引用"""
        self._main_window = main_window

    def get_current_interface(self) -> str:
        """获取当前界面的 objectName"""
        if not self._main_window:
            return ""
        try:
            current = self._main_window.stackedWidget.currentWidget()
            return current.objectName() if current else ""
        except Exception:
            return ""

    # ------------------------------------------------------------------
    # LRU 工具激活管理
    # ------------------------------------------------------------------

    def activate_tools(self, tool_names: list) -> tuple:
        """
        将工具加入 LRU 激活队列。已存在的工具会被移动到队尾（最新位置）。

        scope="ui" 的工具仅供界面操作/录制回放使用，不对 AI 暴露
        （get_tools_for_context 会过滤掉），因此不会被加入激活队列。

        Args:
            tool_names: 待激活的工具名列表（短名或完整名均可）

        Returns:
            (成功激活的工具全名列表, 未找到的工具名列表, 仅 UI 使用的工具全名列表)
        """
        from core.common.action_registry import ActionRegistry

        registry = ActionRegistry.instance()

        activated = []
        not_found = []
        ui_only = []

        for name in tool_names or []:
            if not name:
                continue
            # 通过 registry 判断工具是否存在
            if not registry.has_action(name):
                not_found.append(name)
                continue

            full_name = registry._resolve_name(name)
            meta = registry.get_meta(name)
            # scope="ui" 的工具不对 AI 暴露，禁止激活
            if getattr(meta, "scope", None) != "agent":
                ui_only.append(full_name)
                continue

            token_count = self._estimate_tool_tokens(meta)
            # 写入（或更新）token_count，并移动到队尾表示最新使用
            self._activated_tools[full_name] = token_count
            self._activated_tools.move_to_end(full_name)
            activated.append(full_name)

        if activated or ui_only:
            if activated:
                self._bump_activation_version()
            print(f"[DynamicToolManager] activate_tools: "
                  f"activated={activated}, ui_only={ui_only}, not_found={not_found}, "
                  f"queue_size={len(self._activated_tools)}")

        return activated, not_found, ui_only

    def touch_tool(self, tool_name: str):
        """
        工具被调用时移动到 LRU 最新位置；若该工具尚未在激活队列中则加入。

        后者是「自愈」关键：LLM 可能通过 _tool_by_name 兜底直接调用了未暴露工具
        （执行成功但本轮没有完整 schema）。把它记入激活队列后，策略在轮次边界
        重建工具集，下一轮该工具就会带着完整参数 schema 出现。

        Args:
            tool_name: 工具名（短名或完整名）
        """
        if not tool_name:
            return

        from core.common.action_registry import ActionRegistry

        registry = ActionRegistry.instance()
        # 解析为完整名再匹配队列
        full_name = registry._resolve_name(tool_name) if registry.has_action(tool_name) else tool_name

        if full_name in self._activated_tools:
            self._activated_tools.move_to_end(full_name)
        elif tool_name in self._activated_tools:
            self._activated_tools.move_to_end(tool_name)
        else:
            # 未在队列中：若是 agent 可调用的注册工具则纳入激活队列（自愈）
            try:
                meta = registry.get_meta(full_name)
            except Exception:
                meta = None
            if meta is not None and getattr(meta, "scope", None) == "agent":
                self._activated_tools[full_name] = self._estimate_tool_tokens(meta)
                self._activated_tools.move_to_end(full_name)
                self._bump_activation_version()

    def evict_lru_tools(self, token_budget=None) -> list:
        """
        按 LRU 年龄 × token 贡献量排序，淘汰优先级最高的工具。

        优先级计算：score = token_count * lru_position_weight
        其中 lru_position_weight 从 1.0（最旧）线性递减到 0.1（最新）。
        score 越高越优先被淘汰。

        Args:
            token_budget: 可选，目标 token 预算。若提供则淘汰至总 token <= 预算；
                          若为 None 则清空整个队列。

        Returns:
            被淘汰的工具名列表
        """
        if not self._activated_tools:
            return []

        # 不提供预算：清空队列
        if token_budget is None:
            evicted = list(self._activated_tools.keys())
            self._activated_tools.clear()
            print(f"[DynamicToolManager] evict_lru_tools: cleared {len(evicted)} tools")
            return evicted

        total_tokens = sum(self._activated_tools.values())
        if total_tokens <= token_budget:
            return []

        n = len(self._activated_tools)
        # 计算每个工具的淘汰分数
        scored_tools = []
        for i, (tool_name, token_count) in enumerate(self._activated_tools.items()):
            # i=0 是最旧（队首），i=n-1 是最新（队尾）
            # weight: 1.0 (最旧) → 0.1 (最新)
            if n > 1:
                weight = 1.0 - 0.9 * (i / (n - 1))
            else:
                weight = 1.0
            score = token_count * weight
            scored_tools.append((tool_name, score, token_count))

        # 按分数降序：分数高的优先淘汰
        scored_tools.sort(key=lambda x: x[1], reverse=True)

        evicted = []
        for tool_name, _score, token_count in scored_tools:
            if total_tokens <= token_budget:
                break
            self._activated_tools.pop(tool_name, None)
            evicted.append(tool_name)
            total_tokens -= token_count

        if evicted:
            self._bump_activation_version()
            print(f"[DynamicToolManager] evict_lru_tools: evicted={evicted}, "
                  f"remaining={len(self._activated_tools)}, total_tokens={total_tokens}")

        return evicted

    def get_activated_tool_names(self) -> list:
        """返回当前 LRU 队列中的工具名列表（按 LRU 顺序，最旧在前）"""
        return list(self._activated_tools.keys())

    def activation_version(self) -> int:
        """激活队列版本号（策略用它在轮次边界判断是否需要重建工具集）。"""
        return self._activation_version

    def _bump_activation_version(self):
        self._activation_version += 1

    def reset_activated(self):
        """清空 _activated_tools 队列"""
        size = len(self._activated_tools)
        self._activated_tools.clear()
        if size:
            self._bump_activation_version()
            print(f"[DynamicToolManager] reset_activated: cleared {size} tools")

    # ------------------------------------------------------------------
    # 当前界面 → 分类映射
    # ------------------------------------------------------------------

    def get_interface_categories(self, current_interface: str) -> list:
        """当前界面对应的工具分类（检索加权 + 分层模式分类入口工具用）。"""
        return list(INTERFACE_CATEGORIES.get(current_interface or "", []))

    def get_tools_for_context(self, core_tools: Optional[List[Tool]] = None,
                              user_input: str = "",
                              current_interface: str = "",
                              recent_categories: Optional[list] = None) -> List[Tool]:
        """生成本轮工具列表（等价于默认策略 build_tools 的旧入口）。"""
        return self.build_tools_for_context(
            core_tools=core_tools,
            user_input=user_input,
            current_interface=current_interface,
            recent_categories=recent_categories or [],
        )

    def build_tools_for_context(self, core_tools: Optional[List[Tool]] = None,
                                user_input: str = "",
                                current_interface: str = "",
                                recent_categories: Optional[list] = None) -> List[Tool]:
        """按当前工具暴露策略生成本轮工具列表（delegate 到策略实例）。"""
        strategy = self.get_strategy()
        return strategy.build_tools(
            core_tools=core_tools,
            user_input=user_input,
            current_interface=current_interface,
            recent_categories=recent_categories or [],
        )

    def get_all_ai_action_tools(self) -> list:
        """返回所有 scope="agent" 的 ActionTool 列表（不经过分类过滤）。

        用于补充 _tool_by_name 索引：LLM 可能在 search_tools 后调用不在活跃列表中的工具，
        将所有 AI 工具加入索引可避免 unknown tool 错误。
        这些工具不加入 agent.tools（不占用 LLM token 预算），仅用于工具查找。
        """
        from core.agent.tools.action_tool import ActionTool
        from core.common.action_registry import ActionRegistry
        registry = ActionRegistry.instance()
        all_metas = registry.list_actions()
        tools = []
        seen = set()
        for meta in all_metas:
            if getattr(meta, "scope", None) != "agent":
                continue
            full_name = self._find_full_name(registry, meta.name)
            if not full_name:
                continue
            display_name = full_name.split(".", 1)[1] if "." in full_name else full_name
            if display_name in seen:
                continue
            seen.add(display_name)
            params_schema = self._build_params_schema(meta, registry)
            tools.append(ActionTool(
                action_name=full_name,
                display_name=display_name,
                description=meta.description,
                parameters_schema=params_schema,
            ))
        return tools

    # ------------------------------------------------------------------
    # 内部辅助方法
    # ------------------------------------------------------------------

    def _estimate_tool_tokens(self, meta) -> int:
        """估算工具的 token 消耗量（基于参数数量，简单启发式）"""
        if not meta:
            return 100
        params = getattr(meta, "params", None)
        param_count = len(params) if params else 0
        # 基础 50 token + 每个参数约 50 token（含 schema 描述）
        return 50 + param_count * 50

    def _find_full_name(self, registry, meta_name: str) -> Optional[str]:
        """根据 meta.name 找到完整的注册名（带前缀）"""
        for full_name in registry._actions:
            if full_name == meta_name or full_name.endswith(f".{meta_name}"):
                return full_name
        return meta_name

    def _build_params_schema(self, meta, registry) -> dict:
        """为 action 构建 JSON Schema 格式的参数定义"""
        properties = {}
        required = []

        for param_name, param_def in meta.params.items():
            prop = registry._parse_param_schema(param_def)

            # 处理动态 enum
            if "dynamic_enum" in prop:
                dynamic_values = self._resolve_dynamic_enum(prop.pop("dynamic_enum"))
                if dynamic_values:
                    prop["enum"] = dynamic_values

            properties[param_name] = prop

            if registry._param_required(param_def):
                required.append(param_name)

        return {
            "type": "object",
            "properties": properties,
            "required": required,
        }

    def _resolve_dynamic_enum(self, enum_type: str) -> list:
        """解析动态枚举值"""
        if enum_type == "switch_to_targets":
            return self._get_interface_targets()
        return []

    def _get_interface_targets(self) -> list:
        """从 _plugin_interfaces 动态获取所有可用界面名称。

        只返回 switchTo 实现支持的 target：objectName（如 "AnnotationInterface"）
        和快捷名（如 "annotation"）。显示名不被 switchTo 识别，不放入 enum。
        """
        if not self._main_window:
            return []

        targets = []
        try:
            for widget, (icon, _text, order, route_key) in self._main_window._plugin_interfaces.items():
                # 添加 objectName（如 "AnnotationInterface"）
                if route_key not in targets:
                    targets.append(route_key)
                # 添加快捷名（如 "annotation"）
                short = INTERFACE_SHORT_NAMES.get(route_key)
                if short and short not in targets:
                    targets.append(short)
        except Exception as e:
            print(f"[DynamicToolManager] 获取界面列表失败: {e}")

        return targets
