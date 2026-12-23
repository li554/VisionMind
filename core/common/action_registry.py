# SPDX-License-Identifier: MIT
"""
基于装饰器的 Action 自动注册框架

使用方式：
    @action("select_image", description="选择图片", category="标注", params={"image_index": "int"})
    def select_image(self, image_index: int = 0):
        ...

装饰器在类定义时只做标记，运行时通过 ActionRegistry.register_instance() 扫描实例并注册。
"""

import threading
import weakref
from dataclasses import dataclass, field
from typing import Dict, List, Any, Optional, Callable


# 嵌套调用深度守卫：action 内再调用 action 时，只记录最外层 action，
# 避免 UI action 委托 service action 时录制重复步骤导致回放重复执行。
_nested_call_depth = threading.local()


@dataclass
class ActionMeta:
    """Action 元信息"""
    name: str
    description: str = ""
    category: str = "通用"
    scope: str = "ui"  # "agent"=AI可调用  "ui"=仅供工程回放
    params: Dict[str, Any] = field(default_factory=dict)
    read_only: bool = False  # True=纯查询/分析(计划模式可用) False=会修改数据/文件/配置
    background: bool = False  # True=重计算,agent 调用时在后台线程执行(不阻塞主线程)
    #: 参数的函数签名默认值（注册时从 bound method 提取；仅供 UI 与 agent 参考）
    defaults: Dict[str, Any] = field(default_factory=dict)
    #: 动作归属的插件 id（"core" 表示宿主内置动作）；动作库一级分组按它归类
    plugin: str = ""
    #: 插件显示名（插件清单里的 name）；空则回落到 action_groups.PLUGIN_LABELS
    plugin_label: str = ""
    #: 兼容旧名的别名（注册时一并登记，不进入动作列表、不占分组）
    aliases: tuple = ()

    def to_dict(self) -> Dict:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "scope": self.scope,
            "params": self.params,
            "read_only": self.read_only,
            "background": self.background,
            "defaults": _jsonable_dict(self.defaults),
            "plugin": self.plugin,
            "plugin_label": self.plugin_label,
            "aliases": list(self.aliases or ()),
        }

    def param_spec(self, param_name: str) -> Dict[str, Any]:
        """把一个参数的声明归一成 UI/agent 共用的规格。

        返回 {"type", "description", "enum", "dynamic_enum", "default", "required"}；
        params 支持 4 种写法（见 get_tool_schema 文档），此处统一解析。
        """
        raw = (self.params or {}).get(param_name)
        extra_default = None
        spec: Dict[str, Any] = {
            "type": "str",
            "description": "",
            "enum": None,
            "dynamic_enum": None,
            "default": self.defaults.get(param_name),
            "required": False,
            "default_from_declaration": False,
        }
        if isinstance(raw, str):
            spec["type"] = (raw.strip().lower() or "str")
        elif isinstance(raw, dict):
            spec["type"] = str(raw.get("type", "str") or "str").strip().lower()
            spec["description"] = str(raw.get("description", "") or "")
            enum = raw.get("enum")
            if isinstance(enum, (list, tuple)) and enum:
                spec["enum"] = list(enum)
            dynamic = raw.get("dynamic_enum")
            if dynamic:
                spec["dynamic_enum"] = str(dynamic)
            if "default" in raw:
                extra_default = raw.get("default")
                spec["default"] = extra_default
                spec["default_from_declaration"] = True
            spec["required"] = raw.get("required") in (True, "true", "True")
        return spec


def _jsonable_dict(mapping: Dict[str, Any]) -> Dict[str, Any]:
    """尽量把默认值转成可 JSON 序列化的形式（枚举/对象退化为 repr）。"""
    out: Dict[str, Any] = {}
    import json

    for key, value in dict(mapping or {}).items():
        try:
            json.dumps(value)
            out[key] = value
        except (TypeError, ValueError):
            out[key] = repr(value)
    return out


def _function_defaults(func: Any) -> Dict[str, Any]:
    """从可调用对象的签名里提取参数默认值（忽略 self/cls 与可变参数）。"""
    import inspect

    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError):
        return {}
    out: Dict[str, Any] = {}
    for name, param in sig.parameters.items():
        if name in ("self", "cls"):
            continue
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        if param.default is inspect.Parameter.empty:
            continue
        out[name] = param.default
    return out


def _on_main_thread() -> bool:
    """当前调用是否发生在 Qt 主线程（无 Qt 环境视为是）。

    @action 包装器里的两项副作用——ActionRecorder 录制与 OperationLogger
    界面快照——都必须碰界面控件，只能同步往返主线程执行。主线程正阻塞在
    drain / 关闭流程上时，后台线程（background=True 的 action、搜索扫描器、
    批量标注）若也走这条路就会互等死锁（见 tests/annotation/
    test_search_async.py 的修复记录）。因此后台调用直接跳过这两项可选
    副作用，action 的返回值与业务行为不受影响。
    """
    try:
        from core.common.main_thread_dispatcher import is_main_thread
        return is_main_thread()
    except Exception:
        return True


def action(name: str, description: str = "", category: str = "通用", scope: str = "ui", params: Dict = None, read_only: bool = False, background: bool = False, aliases: tuple = None):
    """
    标记一个方法为可调用的 action。

    装饰器在类定义时执行，将 ActionMeta 附加到函数对象上，
    并包装函数使其执行后自动通知录制器。
    运行时由 ActionRegistry.register_instance() 扫描并注册。

    Args:
        name: action 名称（全局唯一）
        description: 功能描述
        category: 分类（如 "标注"、"输入模拟"、"断言"）
        scope: "agent"=AI可调用  "ui"=仅供工程回放（默认）
        params: 参数描述 {"param_name": "type_or_description"}
        read_only: True=纯查询/分析类（计划模式下仍可见可调用）
        background: True=重计算类（推理/批量/导出等），agent 调用时在后台线程执行，不冻结界面
        aliases: 兼容旧名，注册时一并登记为别名（旧名仍可调用，但不出现在动作列表里）
    """
    meta = ActionMeta(name=name, description=description, category=category,
                      scope=scope, params=params or {}, read_only=read_only,
                      background=background, aliases=tuple(aliases or ()))

    def decorator(func: Callable) -> Callable:
        import functools

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            depth = getattr(_nested_call_depth, 'depth', 0)
            _nested_call_depth.depth = depth + 1
            try:
                # 仅在非嵌套（最外层）调用时录制，避免 UI action 委托
                # service action 时内外两层都被录制、回放重复执行。
                if depth == 0:
                    # 提取调用参数（排除 self/cls）
                    call_params = {}
                    import inspect
                    try:
                        sig = inspect.signature(func)
                        param_names = list(sig.parameters.keys())
                        start = 1 if param_names and param_names[0] in ('self', 'cls') else 0
                        effective_names = param_names[start:]
                        for i, val in enumerate(args[start:]):
                            if i < len(effective_names):
                                call_params[effective_names[i]] = val
                        call_params.update(kwargs)
                    except Exception:
                        call_params = dict(kwargs)

                    # 在调用 func 之前录制，确保对于内部调用 dialog.exec_() 的 action，
                    # action 本身先于对话框内部操作被录制（录制顺序与用户操作顺序一致）。
                    on_main = _on_main_thread()
                    from core.common.action_recorder import ActionRecorder
                    recorder = ActionRecorder.instance()
                    if on_main and recorder.is_recording:
                        # 过滤不可序列化的值
                        record_params = {}
                        for k, v in call_params.items():
                            try:
                                import json
                                json.dumps(v)
                                record_params[k] = v
                            except (TypeError, ValueError):
                                record_params[k] = str(v)
                        recorder.record(meta.name, record_params)

                    # OperationLogger 记录（供意图分析 Agent 使用）：快照要读界面，
                    # 只有主线程调用才做；后台线程跳过以免与阻塞中的主线程互等
                    op_logger = None
                    before_state = {}
                    if on_main:
                        try:
                            from core.agent.operation_logger import OperationLogger, capture_state_snapshot
                            op_logger = OperationLogger.instance()
                            before_state = capture_state_snapshot()
                        except Exception:
                            op_logger = None

                    result = func(*args, **kwargs)

                    if op_logger is not None:
                        try:
                            after_state = capture_state_snapshot()
                            op_logger.record(meta.name, dict(call_params), {}, before_state, after_state)
                        except Exception:
                            pass
                    return result
                return func(*args, **kwargs)
            finally:
                _nested_call_depth.depth = depth

        wrapper._action_meta = meta
        return wrapper

    return decorator


class ActionRegistry:
    """
    运行时 action 注册表

    管理所有已注册的 action，支持：
    - 通过 @action 装饰器自动发现
    - 别名机制（兼容旧名称）
    - AI 助手工具 schema 导出
    """

    _instance: Optional['ActionRegistry'] = None

    def __init__(self):
        # name -> (instance, bound_method, meta)
        self._actions: Dict[str, tuple] = {}
        # alias -> canonical_name
        self._aliases: Dict[str, str] = {}
        # 注册表变更订阅者（动作库模型等界面据此增量刷新）
        #: 订阅项：(WeakMethod | None, 强引用回调 | None)，绑定方法走弱引用
        self._listeners: List[Any] = []

    @classmethod
    def instance(cls) -> 'ActionRegistry':
        """获取全局单例"""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset(cls):
        """重置单例（仅用于测试）"""
        cls._instance = None

    # ------------------------------------------------------------ 变更订阅
    def subscribe(self, callback: Callable[[], None]) -> Callable[[], None]:
        """订阅注册表变更（注册 / 注销 / 别名）。

        回调在注册方线程同步触发，单个回调抛异常不会影响其余回调，也不会
        让注册失败。返回退订函数。

        绑定方法按弱引用保存：订阅方（例如测试页的桥接对象）被回收后不会
        继续收到通知，注册表也不会因此长期持有整个界面对象。
        """
        if not callable(callback):
            return lambda: None
        ref = None
        if getattr(callback, "__self__", None) is not None:
            try:
                ref = weakref.WeakMethod(callback)
            except TypeError:
                ref = None
        entry = (ref, None if ref is not None else callback)
        self._listeners.append(entry)

        def unsubscribe() -> None:
            try:
                self._listeners.remove(entry)
            except ValueError:
                pass

        return unsubscribe

    def _notify(self) -> None:
        """通知订阅者；订阅者异常只打印，不影响注册结果。"""
        alive = []
        for entry in list(self._listeners):
            ref, held = entry
            callback = ref() if ref is not None else held
            if callback is None:  # 弱引用已失效：顺手清理
                continue
            alive.append(entry)
            try:
                callback()
            except Exception as exc:  # noqa: BLE001 - 订阅者问题不能拖垮注册
                print(f"[ActionRegistry] 变更回调异常: {exc!r}")
        if len(alive) != len(self._listeners):
            self._listeners = alive

    def register_instance(self, instance: object, prefix: str = "",
                          plugin: str = "", plugin_label: str = ""):
        """
        扫描实例的类 MRO，注册所有带 @action 装饰器的方法。

        Args:
            instance: 要扫描的对象实例
            prefix: 名称前缀（如 "annotation"），最终 action 名为 "prefix.name"。
                     如果 meta.name 已以 "prefix." 开头，则不重复添加 prefix。
            plugin: 动作归属的插件 id（"core" 表示宿主内置动作），动作库按它分组
            plugin_label: 插件显示名（插件清单里的 name），空则回落到默认映射
        """
        registered = []
        seen_names = set()  # 避免子类覆盖父类方法时重复注册

        for cls in type(instance).__mro__:
            if cls is object:
                continue
            for attr_name in vars(cls):
                if attr_name in seen_names:
                    continue
                attr = vars(cls).get(attr_name)
                if attr is None:
                    continue
                # 检查是否是函数且有 _action_meta
                if callable(attr) and hasattr(attr, '_action_meta'):
                    meta = attr._action_meta
                    # 如果 meta.name 已以 "prefix." 开头，则不再重复添加
                    if prefix and meta.name.startswith(f"{prefix}."):
                        full_name = meta.name
                    else:
                        full_name = f"{prefix}.{meta.name}" if prefix else meta.name
                    if full_name not in self._actions:
                        bound = getattr(instance, attr_name)
                        meta = self._with_defaults(meta, bound)
                        meta = self._tag(meta, plugin, plugin_label)
                        self._actions[full_name] = (instance, bound, meta)
                        self._register_declared_aliases(meta, full_name, prefix)
                        registered.append(full_name)
                    seen_names.add(attr_name)

        if registered:
            print(f"[ActionRegistry] 注册 {len(registered)} 个 action 来自 {type(instance).__name__}: {registered}")
            self._notify()

    def register_callable(self, name: str, func: Callable,
                          meta: Optional[ActionMeta] = None,
                          plugin: str = "", plugin_label: str = "") -> bool:
        """注册一个独立可调用对象（插件 commands 贡献点使用，无宿主实例）。

        name 必须是完整名（含点），如 "example.hello.greet"。
        plugin / plugin_label: 归属插件 id 与显示名，供动作库分组。
        """
        full_name = (name or "").strip()
        if not full_name or "." not in full_name:
            print("[ActionRegistry] 拒绝注册 command %r：名称必须形如 插件.域.动作" % name)
            return False
        if full_name in self._actions:
            print(f"[ActionRegistry] 跳过重复 action: {full_name}")
            return False
        if meta is None:
            meta = ActionMeta(name=full_name)
        elif meta.name != full_name:
            meta = ActionMeta(name=full_name, description=meta.description,
                              category=meta.category, scope=meta.scope,
                              params=meta.params, read_only=meta.read_only,
                              background=meta.background,
                              plugin=meta.plugin, plugin_label=meta.plugin_label,
                              aliases=meta.aliases)
        meta = self._with_defaults(meta, func)
        meta = self._tag(meta, plugin, plugin_label)
        self._actions[full_name] = (None, func, meta)
        self._register_declared_aliases(meta, full_name)
        self._notify()
        return True

    def _register_declared_aliases(self, meta: "ActionMeta", full_name: str,
                                   prefix: str = "") -> None:
        """把 meta.aliases 里声明的旧名登记为别名（不参与列表与分组）。

        alias 既可以写完整旧名，也可以写去掉插件前缀的相对名；两种形式都会被
        登记，保证 call('旧名') 与 call('插件.旧名') 都能命中。
        """
        for alias in (meta.aliases or ()):
            alias = (alias or "").strip()
            if not alias:
                continue
            names = [alias]
            if prefix and not alias.startswith(prefix + "."):
                names.append("%s.%s" % (prefix, alias))
            for name in names:
                if name != full_name:
                    self._aliases[name] = full_name

    @staticmethod
    def _with_defaults(meta: "ActionMeta", func: Any) -> "ActionMeta":
        """给 meta 附加函数签名里的默认值（不改动共享对象）。"""
        defaults = _function_defaults(func)
        if not defaults:
            return meta
        merged = dict(meta.defaults or {})
        merged.update(defaults)
        clone = ActionMeta(name=meta.name, description=meta.description,
                           category=meta.category, scope=meta.scope,
                           params=meta.params, read_only=meta.read_only,
                           background=meta.background, defaults=merged,
                           plugin=meta.plugin, plugin_label=meta.plugin_label,
                           aliases=meta.aliases)
        return clone

    @staticmethod
    def _tag(meta: "ActionMeta", plugin: str, plugin_label: str) -> "ActionMeta":
        """给 meta 补上插件归属（不改动共享对象；无需变更时原样返回）。"""
        plugin = (plugin or "").strip()
        label = (plugin_label or "").strip()
        if not plugin and not label:
            return meta
        if meta.plugin == plugin and meta.plugin_label == label:
            return meta
        return ActionMeta(name=meta.name, description=meta.description,
                          category=meta.category, scope=meta.scope,
                          params=meta.params, read_only=meta.read_only,
                          background=meta.background,
                          defaults=dict(meta.defaults or {}),
                          plugin=plugin or meta.plugin,
                          plugin_label=label or meta.plugin_label,
                          aliases=meta.aliases)

    def unregister_action(self, name: str) -> bool:
        """移除一个 action（插件卸载时用）。别名不会被清除。"""
        resolved = self._resolve_name(name)
        removed = self._actions.pop(resolved, None) is not None
        if removed:
            self._drop_aliases(resolved)
            self._notify()
        return removed

    def _drop_aliases(self, target: str) -> None:
        """动作被注销时一并清掉指向它的别名，避免留下悬空别名。"""
        for alias, canonical in list(self._aliases.items()):
            if canonical == target:
                self._aliases.pop(alias, None)

    def unregister_instance(self, instance: object) -> int:
        """移除某实例注册的全部 action（插件页/服务卸载时用）。"""
        if instance is None:
            return 0
        victims = [n for n, tup in self._actions.items() if tup[0] is instance]
        for n in victims:
            self._actions.pop(n, None)
        if victims:
            for n in victims:
                self._drop_aliases(n)
            self._notify()
        return len(victims)

    def register_alias(self, alias: str, canonical_name: str):
        """
        注册别名，使旧名称仍可使用。

        Args:
            alias: 别名（如 "select_image"）
            canonical_name: 规范名称（如 "annotation.select_image"）
        """
        self._aliases[alias] = canonical_name
        self._notify()

    def call(self, name: str, params: Dict = None, **kwargs) -> Any:
        """
        调用已注册的 action。

        Args:
            name: action 名称（支持别名）
            params: 参数字典（优先级高于 kwargs）
            **kwargs: 传递给 action 方法的参数

        Returns:
            action 方法的返回值

        Raises:
            KeyError: action 未注册
        """
        resolved = self._resolve_name(name)
        if resolved not in self._actions:
            raise KeyError(f"Action '{name}' 未注册 (已解析为 '{resolved}')")
        _, bound, meta = self._actions[resolved]
        # 合并参数
        all_kwargs = {}
        if params:
            all_kwargs.update(params)
        all_kwargs.update(kwargs)
        # 过滤掉不属于目标方法参数的 kwargs
        all_kwargs = self._filter_kwargs(bound, all_kwargs)
        result = bound(**all_kwargs)

        return result

    def has_action(self, name: str) -> bool:
        """检查 action 是否存在"""
        resolved = self._resolve_name(name)
        return resolved in self._actions

    def get_action(self, name: str) -> Optional[Callable]:
        """获取 action 的可调用方法"""
        resolved = self._resolve_name(name)
        if resolved in self._actions:
            return self._actions[resolved][1]
        return None

    def get_instance(self, name: str):
        """获取 action 所属实例"""
        resolved = self._resolve_name(name)
        if resolved in self._actions:
            return self._actions[resolved][0]
        return None

    def get_meta(self, name: str) -> Optional[ActionMeta]:
        """获取 action 的元信息"""
        resolved = self._resolve_name(name)
        if resolved in self._actions:
            return self._actions[resolved][2]
        return None

    def list_actions(self, category: str = None) -> List[ActionMeta]:
        """
        列出所有已注册的 action。

        Args:
            category: 按分类过滤（可选）
        """
        metas = [meta for _, _, meta in self._actions.values()]
        if category:
            metas = [m for m in metas if m.category == category]
        return sorted(metas, key=lambda m: (m.category, m.name))

    def describe_action(self, name: str) -> Optional[Dict]:
        """返回一个 action 的完整描述（含参数规格、默认值、枚举、别名、owner）。

        供 agent 的 action.describe 与测试界面的「详情」共用。
        """
        resolved = self._resolve_name(name)
        entry = self._actions.get(resolved)
        if entry is None:
            return None
        instance, _bound, meta = entry
        params: Dict[str, Dict] = {}
        for param_name in (meta.params or {}):
            params[param_name] = meta.param_spec(param_name)
        aliases = sorted([alias for alias, target in self._aliases.items() if target == resolved])
        return {
            "name": resolved,
            "aliases": aliases,
            "description": meta.description,
            "category": meta.category,
            "scope": meta.scope,
            "read_only": meta.read_only,
            "background": meta.background,
            "owner": type(instance).__name__ if instance is not None else "",
            "plugin": meta.plugin,
            "plugin_label": meta.plugin_label,
            "params": params,
            "defaults": _jsonable_dict(meta.defaults),
            "usage": self._build_usage(resolved, meta),
        }

    @staticmethod
    def _build_usage(name: str, meta: "ActionMeta") -> Dict:
        """给出一份可直接照抄的调用示例（只含必填与有默认值的参数）。"""
        example = {}
        for param_name in (meta.params or {}):
            spec = meta.param_spec(param_name)
            if spec.get("required") or spec.get("default") is not None:
                if spec.get("enum"):
                    example[param_name] = spec["enum"][0]
                elif spec.get("default") is not None:
                    example[param_name] = spec["default"]
                else:
                    example[param_name] = ""
        return {"action": name, "params": example}

    def list_categories(self) -> List[str]:
        """列出所有分类"""
        categories = set()
        for _, _, meta in self._actions.values():
            categories.add(meta.category)
        return sorted(categories)

    def get_tool_schema(self) -> List[Dict]:
        """
        生成 AI 助手可用的工具调用 schema（OpenAI Function Calling 格式）。

        支持 params 的三种格式：
        - 格式1（简单字符串）: {"name": "str"} → {"type": "string"}
        - 格式2（带描述）: {"name": {"type": "str", "description": "xxx"}}
        - 格式3（带enum）: {"name": {"type": "str", "enum": [...], "description": "xxx"}}
        - 格式4（动态enum）: {"name": {"type": "str", "dynamic_enum": "xxx"}}

        Returns:
            工具描述列表
        """
        tools = []
        for name, (_, _, meta) in sorted(self._actions.items()):
            properties = {}
            required = []
            for param_name, param_def in meta.params.items():
                prop = self._parse_param_schema(param_def)
                properties[param_name] = prop
                if self._param_required(param_def):
                    required.append(param_name)

            tools.append({
                "type": "function",
                "function": {
                    "name": name,
                    "description": meta.description,
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": required,
                    },
                },
            })
        return tools

    @staticmethod
    def _parse_param_schema(param_def) -> Dict:
        """
        解析单个参数的 schema，支持字符串和字典两种格式。

        Args:
            param_def: 参数定义，可以是：
                - "str" / "int" 等简单类型字符串
                - {"type": "str", "description": "xxx", "enum": [...], "dynamic_enum": "xxx"}
        """
        if isinstance(param_def, str):
            # 格式1: 简单类型字符串
            type_str = "string"
            ptype = param_def.lower().strip()
            if ptype in ("int", "integer"):
                type_str = "integer"
            elif ptype in ("float", "number", "double"):
                type_str = "number"
            elif ptype in ("bool", "boolean"):
                type_str = "boolean"
            elif ptype in ("list", "array"):
                type_str = "array"
            elif ptype in ("dict", "object"):
                type_str = "object"
            return {"type": type_str}

        if isinstance(param_def, dict):
            # 格式2/3/4: 字典格式
            result = {}

            # 类型
            raw_type = param_def.get("type", "str").lower().strip()
            type_map = {
                "str": "string", "string": "string",
                "int": "integer", "integer": "integer",
                "float": "number", "number": "number", "double": "number",
                "bool": "boolean", "boolean": "boolean",
                "list": "array", "array": "array",
                "dict": "object", "object": "object",
            }
            result["type"] = type_map.get(raw_type, "string")

            # 描述
            if "description" in param_def:
                result["description"] = param_def["description"]

            # 静态 enum
            if "enum" in param_def:
                result["enum"] = param_def["enum"]

            # 动态 enum 标记（运行时由 DynamicToolManager 解析）
            if "dynamic_enum" in param_def:
                result["dynamic_enum"] = param_def["dynamic_enum"]

            return result

        # fallback
        return {"type": "string"}

    @staticmethod
    def _param_required(param_def) -> bool:
        """判断参数是否为必填。

        dict 格式的 params 支持 "required": true 标记，用于生成 OpenAI
        Function Calling schema 的 required 数组，让 LLM 知道必须提供该参数。
        """
        return isinstance(param_def, dict) and param_def.get("required") in (True, "true", "True")

    def _resolve_name(self, name: str) -> str:
        """解析名称到规范名称：精确匹配 → 别名匹配 → 后缀匹配

        后缀匹配存在多候选（如 UI 的 category.add_category 与 service 的
        manual.add_category 都匹配 "add_category"）时，优先解析为 scope="ui"
        的 action，保证测试配置里的短名行为与纯 UI 架构一致；agent 始终使用
        完整注册名（如 annotation.manual.add_category），走精确匹配不受影响。
        """
        # 1. 精确匹配
        if name in self._actions:
            return name
        # 2. 别名匹配
        if name in self._aliases:
            return self._aliases[name]
        # 3. 后缀匹配：如 "toggle_tool" 匹配 "annotation.toggle_tool"
        suffix = f".{name}"
        matches = [canonical for canonical in self._actions if canonical.endswith(suffix)]
        if not matches:
            return name
        if len(matches) > 1:
            for canonical in matches:
                if self._actions[canonical][2].scope == "ui":
                    return canonical
        return matches[0]

    @staticmethod
    def _filter_kwargs(bound: Callable, kwargs: Dict) -> Dict:
        """
        过滤 kwargs，只保留目标方法接受的参数。

        避免因 step dict 中的多余字段导致 TypeError。
        """
        import inspect
        try:
            sig = inspect.signature(bound)
            params = sig.parameters
            # 如果方法有 **kwargs，直接返回所有参数
            for p in params.values():
                if p.kind == inspect.Parameter.VAR_KEYWORD:
                    return kwargs
            # 只保留方法接受的参数
            return {k: v for k, v in kwargs.items() if k in params}
        except (ValueError, TypeError):
            return kwargs

    def __len__(self) -> int:
        return len(self._actions)

    def __contains__(self, name: str) -> bool:
        return self.has_action(name)
