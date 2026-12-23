# SPDX-License-Identifier: MIT
"""模型能力契约（capability: "models"）。

消费方（标注插件、配置界面、Agent 动作）只依赖本模块的 `ModelProvider` 接口，
不 import 任何具体模型包装类，于是"模型从哪来"（模型插件 / 内置扩展位 /
用户自定义权重）对消费方透明。

实现分层
--------
- 内置实现 `builtin_provider` 由 `core/builtin_contributions.py` 以
  owner="core" 登记为 capability "models"；
- 插件可贡献自己的 provider（`contributes.capabilities`），带
  `replace: true` 时覆盖内置（默认内置优先）。

数据来源
--------
- `core.backend.model_catalog`：插件贡献的清单条目 + 可选内置扩展位 resources/models.json；
- `core.backend.core.ModelFactory`：按 role 过滤的 model_type 列表（含用户自定义）；
- `core.backend.models.registry`：wrapper 类与元信息（插件注册的也在里面）。
"""
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from core.backend import model_catalog
from core.backend.models.registry import canonical_role

#: 角色 id 语法：小写字母开头，只允许小写字母/数字/下划线
ROLE_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass
class RoleSpec:
    """一个可选模型分组（菜单一级项）。插件可用 modelRoles 贡献点新增。"""

    id: str
    label: str
    order: int = 60
    icon: str = ""
    description: str = ""
    #: 该角色的 enable 白名单设置键（如 enabled_interactive_models）；None 表示不过滤
    enabled_key: Optional[str] = None
    #: 默认能力（模型没有显式声明 capabilities 时按角色推导）
    capabilities: List[str] = field(default_factory=list)
    #: 历史过滤接口：ModelFactory 上按该角色过滤的方法名。
    #: 空表示不做历史特例，直接走注册表按 role 过滤（插件新增角色即如此）。
    legacy_getter: str = ""
    owner: str = "core"

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "order": self.order,
            "icon": self.icon,
            "description": self.description,
            "enabledKey": self.enabled_key,
            "capabilities": list(self.capabilities),
            "owner": self.owner,
        }


#: 内置角色（与历史菜单一一对应）。能力与过滤接口都声明在角色条目上，
#: 因此新增/删除角色不需要再改 model_api 里的分支代码。
BUILTIN_ROLE_SPECS = (
    RoleSpec("interactive", "交互模型", 10, enabled_key="enabled_interactive_models",
             capabilities=["segment_interactive"], legacy_getter="get_interactive_models"),
    RoleSpec("example", "示例模型", 20, enabled_key="enabled_auto_models",
             capabilities=["segment_example"], legacy_getter="get_auto_models"),
    RoleSpec("refine", "细化模型", 30,
             capabilities=["refine"], legacy_getter="get_refine_models"),
    RoleSpec("plain", "普通模型", 40, enabled_key="enabled_plain_models",
             capabilities=["segment_plain"], legacy_getter="get_plain_models"),
    # 多任务大模型（如 WeVisOne）额外可作为「文本标注 / 图像理解」消费方；
    # 不设 enabled_key：不提供白名单就意味着该角色默认展示全部可用模型。
    RoleSpec("text", "文本标注模型", 50, capabilities=["segment_text"],
             description="按文本/表达式提示直接产出标注的模型"),
    RoleSpec("understand", "图像理解模型", 60, capabilities=["prompt_gen"],
             description="产出描述、类别或提示词，不直接落标注的模型"),
)

#: 内置角色 id（顺序即默认菜单顺序低到高由 order 决定）。
#: 仅含走历史过滤接口的角色；只用于兼容旧代码的"是否为内置角色"判断。
MODEL_ROLES = tuple(s.id for s in BUILTIN_ROLE_SPECS if s.legacy_getter)

#: 角色表：id -> RoleSpec（内置先就位，插件可追加）
_roles: Dict[str, RoleSpec] = {spec.id: spec for spec in BUILTIN_ROLE_SPECS}

#: 适配器表：model_id -> {instance, factory, capabilities, owner}
_adapters: Dict[str, dict] = {}


def list_roles() -> List[RoleSpec]:
    """按 (order, id) 排序返回所有角色。"""
    return sorted(_roles.values(), key=lambda s: (s.order, s.id))


def role_spec(role_id: str) -> Optional[RoleSpec]:
    return _roles.get(canonical_role(role_id))


def has_role(role_id: str) -> bool:
    return canonical_role(role_id) in _roles


def role_label(role_id: str) -> str:
    """角色的人类可读名（未注册角色回退为 id 本身）。

    消费端一律用本函数取显示名，不要各自写死
    {"interactive": "交互模型", ...}：插件新增角色后写死的表会漏。
    """
    rid = canonical_role(role_id)
    spec = _roles.get(rid)
    if spec is not None and (spec.label or "").strip():
        return spec.label.strip()
    return rid


def role_enabled_key(role_id: str) -> str:
    """角色白名单设置键（RoleSpec.enabledKey 优先，未声明时按历史键名回退）。

    enabledKey 为 None 表示该角色不做白名单过滤，直接展示全部可用模型；
    但需要"记住已选模型"的场景仍需要一个稳定的键名，故回退成
    enabled_<role>_models（内置角色沿用历史键名，保证旧配置可读）。
    """
    rid = canonical_role(role_id)
    spec = _roles.get(rid)
    if spec is not None and getattr(spec, "enabled_key", None):
        return str(spec.enabled_key)
    return "enabled_%s_models" % rid


def register_role(role_id: str, label: str, order: int = 60, icon: str = "",
                  description: str = "", enabled_key: Optional[str] = None,
                  capabilities: Optional[List[str]] = None, owner: str = "core") -> bool:
    """注册一个模型角色（先注册者赢；内置角色不可被插件覆盖）。"""
    rid = canonical_role(role_id)
    if not rid:
        print("[ModelRoles] 跳过角色：id 为空")
        return False
    if not ROLE_ID_RE.match(rid):
        print("[ModelRoles] 跳过角色 %r：只允许小写字母开头的 [a-z0-9_]" % rid)
        return False
    existing = _roles.get(rid)
    if existing is not None and existing.owner != owner:
        print("[ModelRoles] 跳过角色 %r：已被 %s 占用（先注册者赢）" % (rid, existing.owner))
        return False
    _roles[rid] = RoleSpec(
        id=rid,
        label=(label or rid).strip(),
        order=int(order),
        icon=icon or "",
        description=description or "",
        enabled_key=(enabled_key or None),
        capabilities=[str(c) for c in (capabilities or []) if str(c).strip()],
        # 同 owner 重复注册时保留既有的历史过滤接口声明，避免被重置成"走注册表"
        legacy_getter=getattr(existing, "legacy_getter", "") if existing is not None else "",
        owner=owner,
    )
    return True


def register_adapter(model_id: str, adapter: Any = None, factory: Optional[Callable] = None,
                     capabilities: Optional[List[str]] = None, owner: str = "core") -> bool:
    """登记模型适配器（实例或工厂）与其能力标签。"""
    mid = (model_id or "").strip()
    if not mid:
        print("[ModelAdapters] 跳过适配器：model_id 为空")
        return False
    if adapter is None and factory is None and not capabilities:
        print("[ModelAdapters] 跳过适配器 %r：adapter / factory / capabilities 至少给一个" % mid)
        return False
    existing = _adapters.get(mid)
    if existing is not None and existing.get("owner", "core") != owner:
        print("[ModelAdapters] 跳过适配器 %r：已被 %s 占用（先注册者赢）"
              % (mid, existing.get("owner", "core")))
        return False
    _adapters[mid] = {
        "instance": adapter,
        "factory": factory,
        "capabilities": [str(c) for c in (capabilities or []) if str(c).strip()],
        "owner": owner,
    }
    return True


def unregister_role(role_id: str, owner: Optional[str] = None) -> bool:
    """撤销一个角色（插件卸载用；内置角色/protected owner 不受影响）。"""
    rid = (role_id or "").strip()
    spec = _roles.get(rid)
    if spec is None or spec.owner == "core":
        return False
    if owner and spec.owner != owner:
        return False
    _roles.pop(rid, None)
    # 角色卡片由 role 表驱动、会自动消失；但它的派生设置键不会，顺手清掉，
    # 免得 core.json 里长期留着 <role>_model 这样的字符串条目。
    try:
        from core.view.model_roles import drop_role_settings
        drop_role_settings(rid)
    except Exception as e:  # noqa: BLE001
        print(f"[ModelAPI] 清理角色 {rid} 的设置项失败: {e}")
    return True


def unregister_adapter(model_id: str, owner: Optional[str] = None) -> bool:
    """撤销一个模型的适配器与能力声明。"""
    mid = (model_id or "").strip()
    rec = _adapters.get(mid)
    if rec is None:
        return False
    if owner and rec.get("owner") != owner:
        return False
    _adapters.pop(mid, None)
    return True


def get_adapter(model_id: str):
    """取模型适配器实例（首次取用时调用 factory 惰性构造）。"""
    rec = _adapters.get((model_id or "").strip())
    if not rec:
        return None
    inst = rec.get("instance")
    if inst is None and rec.get("factory") is not None:
        try:
            inst = rec["factory"]()
        except Exception as exc:  # 适配器构造失败不应带崩标注
            print("[ModelAdapters] 构造适配器 %r 失败: %s" % (model_id, exc))
            inst = None
        rec["instance"] = inst
    return inst


def declared_capabilities() -> Dict[str, List[str]]:
    """显式声明过能力的 model_id -> 能力列表。"""
    return {mid: list(rec.get("capabilities") or [])
            for mid, rec in _adapters.items() if rec.get("capabilities")}


def capabilities_of(model_id: str) -> List[str]:
    """模型能力：显式声明优先，其次按角色推导。"""
    mid = (model_id or "").strip()
    if not mid:
        return []
    declared = (_adapters.get(mid) or {}).get("capabilities")
    if declared:
        return list(declared)
    entry = model_catalog.get_model(mid) or {}
    declared = entry.get("capabilities") if isinstance(entry, dict) else None
    if declared:
        return [str(c) for c in declared]
    from core.backend.models import get_registry
    info = get_registry().get(mid) or {}
    roles = [canonical_role(r) for r in (info.get("roles") or []) if r]
    if not roles:
        role = info.get("role") or ""
        roles = [canonical_role(role)] if role else []
    if not roles:
        from core.backend.model_instances import instance_store
        roles = instance_store.roles_for(mid)
    caps: List[str] = []
    for role in roles:
        spec = _roles.get(role)
        defaults = list(spec.capabilities) if spec is not None else []
        for cap in defaults:
            if cap not in caps:
                caps.append(cap)
    return caps


def has_capability(model_id: str, capability: str) -> bool:
    return (capability or "") in capabilities_of(model_id)


def unregister_owner(owner: str) -> int:
    """撤销某 owner 的角色与适配器（内置 owner="core" 不受影响）。"""
    if not owner or owner == "core":
        return 0
    removed = 0
    for rid in [r for r, s in _roles.items() if s.owner == owner]:
        _roles.pop(rid, None)
        removed += 1
    for mid in [m for m, rec in _adapters.items() if rec.get("owner") == owner]:
        _adapters.pop(mid, None)
        removed += 1
    return removed


class DefaultSegmentAdapter:
    """没有显式适配器时的兜底：按 model_id 新建实例并调用 predict。

    只提供 segment()；声明 prompt_gen 等能力需要插件自带 adapter。
    """

    capabilities: tuple = ()
    owner = "core"

    def __init__(self, model_id: str):
        self.model_id = model_id

    def available(self) -> bool:
        return True

    def segment(self, image, **kwargs):
        from core.backend.core import ModelFactory
        model = ModelFactory.create(self.model_id)
        if model is None:
            raise RuntimeError("模型 %s 不可用（缺少权重或未注册）" % self.model_id)
        return model.predict(image, **kwargs)


class ModelProvider:
    """模型能力的默认实现（无状态，查询时读当前注册表）。"""

    name = "models"

    # ---- 查询 --------------------------------------------------------
    def list_ids(self, role: Optional[str] = None,
                 task_type: Optional[str] = None) -> List[str]:
        """按角色列出可用 model_type（role=None 时按角色顺序返回全部）。

        内置四类沿用 ModelFactory 的既有顺序（含实例），其它已注册角色
        （text / understand / 插件新增角色）走注册表按角色过滤。
        task_type 非空时只返回声明支持该任务的模型。
        """
        if role is None:
            ids: List[str] = []
            for spec in list_roles():
                for mid in self.list_ids(spec.id, task_type):
                    if mid not in ids:
                        ids.append(mid)
            return ids
        rid = canonical_role(role)
        spec = _roles.get(rid)
        if spec is not None and spec.legacy_getter:
            return self._legacy_ids(spec.legacy_getter, task_type)
        return self._registry_ids(rid, task_type)

    @staticmethod
    def _legacy_ids(getter: str, task_type: Optional[str] = None) -> List[str]:
        """按角色声明的历史过滤接口名取候选模型（接口不存在时返回空）。"""
        from core.backend.core import ModelFactory
        fn = getattr(ModelFactory, getter, None)
        if not callable(fn):
            return []
        return list(fn(task_type))

    @staticmethod
    def _registry_ids(role: str, task_type: Optional[str] = None) -> List[str]:
        from core.backend.core import ModelFactory
        return ModelFactory.get_models_by_role(role, task_type)

    # ---- 模型实例 --------------------------------------------------
    def list_instances(self) -> List[dict]:
        from core.backend.model_instances import instance_store
        return instance_store.list()

    def add_instance(self, name: str, type_id: str, weight_path: str,
                     roles: Optional[List[str]] = None,
                     tasks: Optional[List[str]] = None,
                     check_path: bool = True):
        from core.backend.model_instances import instance_store
        return instance_store.add(name, type_id, weight_path, roles=roles, tasks=tasks,
                                  check_path=check_path)

    def update_instance(self, name: str, **fields):
        from core.backend.model_instances import instance_store
        return instance_store.update(name, **fields)

    def remove_instance(self, name: str):
        from core.backend.model_instances import instance_store
        return instance_store.remove(name)

    def role_specs(self) -> List[dict]:
        """所有模型角色（内置 + 插件注册），供界面生成菜单。"""
        return [spec.as_dict() for spec in list_roles()]

    def capabilities_of(self, model_id: str) -> List[str]:
        """该模型能提供的消费能力（显式声明优先，其次按角色推导）。"""
        return capabilities_of(model_id)

    def get_adapter(self, model_id: str):
        """取模型适配器（可能为 None；无适配器时消费点只能走内置链路）。"""
        return get_adapter(model_id)

    def role_of(self, model_id: str) -> Optional[str]:
        if not model_id:
            return None
        from core.backend.model_instances import instance_store
        if instance_store.get(model_id) is not None:
            roles = instance_store.roles_for(model_id)
            return roles[0] if roles else None
        from core.backend.models import get_registry
        info = get_registry().get(model_id)
        return info.get("role") if info else None

    def descriptor(self, model_id: str) -> Optional[dict]:
        """单个模型的描述（清单条目 ∪ 注册表元信息）。"""
        if not model_id:
            return None
        from core.backend.models import get_registry
        info = get_registry().get(model_id) or {}
        entry = model_catalog.get_model(model_id) or {}
        if not info and not entry:
            return None
        out = dict(entry)
        out.setdefault("id", model_id)
        out.setdefault("name", entry.get("name") or model_id)
        out.setdefault("role", info.get("role") or "interactive")
        out.setdefault("category", info.get("category") or model_id)
        if info:
            cls = info.get("wrapper_class")
            out["_registry"] = {
                "wrapper": getattr(cls, "__name__", "") if cls is not None else "",
                "owner": info.get("owner", "core"),
                "img_size": info.get("img_size"),
            }
        return out

    def descriptors(self, role: Optional[str] = None) -> List[dict]:
        rows = []
        for mid in self.list_ids(role):
            d = self.descriptor(mid)
            if d:
                rows.append(d)
        return rows

    def is_ready(self, model_id: str) -> bool:
        """权重是否就位（无法判定时按就绪处理，避免误禁用）。"""
        try:
            from core.backend.model_instances import instance_store
            rec = instance_store.get(model_id)
            if rec is not None:
                path = rec.get("weight_path", "")
                return bool(path) and os.path.exists(path)
            from core.backend.core import ModelFactory
            path = ModelFactory._get_weight_path(model_id)
        except Exception:
            return True
        if not path:
            return True
        return os.path.exists(path)

    def predictor(self, role: str = "interactive"):
        """取当前活动的推理器（交互式 / 示例）。"""
        from core.backend.core import get_example_predictor, get_interactive_predictor
        from core.backend.models.registry import canonical_role
        if canonical_role(role) == "example":
            return get_example_predictor()
        return get_interactive_predictor()

    def revision(self) -> int:
        """清单版本号，用于缓存失效（模型增减时变化）。"""
        return model_catalog.revision()

    # ---- 诊断 --------------------------------------------------------
    def describe(self) -> Dict[str, Any]:
        return {
            "provider": type(self).__name__,
            "roles": {spec.id: len(self.list_ids(spec.id)) for spec in list_roles()},
            "instances": len(self.list_instances()),
            "declaredCapabilities": declared_capabilities(),
            "revision": self.revision(),
        }


#: 内置 provider（由 builtin_contributions 以 owner="core" 登记）
builtin_provider = ModelProvider()
