# SPDX-License-Identifier: MIT
from typing import Dict, List, Optional
import inspect


# Global registry: populated by model plugins (register_wrapper) at load time
_registry: Dict[str, dict] = {}

#: owner -> {model_type, ...}；"core" 内置（不可回收），其余为插件贡献
_owners: Dict[str, set] = {}


#: 服务端内置契约桩的模型 id（对应 core/server/plugin_loader.py 的 STUB_MODEL_ID）。
#:
#: 桩模型只在不加载任何模型插件时存在，用来跑通契约而不需要权重；它不是一个
#: 可用的真实模型，任何「可选模型」列表都应把它剔掉。单一事实源放在这里，
#: 设置页候选与标注页菜单共用。
PLACEHOLDER_MODEL_IDS = frozenset({"stub"})


#: 角色 id 的历史别名。
#:
#: 注册表/清单用的是 "example"，而标注界面的「示例模型」页与旧的自定义模型
#: 接口用的是 "auto"；instance_store 的旧数据迁移也按同一张表折算。
#: 单一事实源放在这里（最底层，不 import 上层模块），core.py / model_api.py /
#: model_instances.py 统一调用 canonical_role。
ROLE_ALIASES: Dict[str, str] = {"auto": "example"}


def canonical_role(role_id: Optional[str]) -> str:
    """角色 id 归一（小写 + 别名），不校验是否已注册。"""
    rid = (role_id or "").strip().lower()
    return ROLE_ALIASES.get(rid, rid)


def _merge_roles(role: Optional[str], roles: Optional[List[str]]) -> List[str]:
    """角色声明：roles 优先，role 作为单值兼容；统一折算成规范 id。"""
    raw = [str(r) for r in roles if r] if roles else ([str(role)] if role else [])
    return [canonical_role(r) for r in dict.fromkeys(raw)]


def _entry(cls, model_type: str, img_size: int, weight_path_key: Optional[str],
           category: str, role: Optional[str], roles: Optional[List[str]],
           tasks: Optional[List[str]], require_weights: bool,
           infer_tasks_from_weights: bool,
           accepted_exts: Optional[List[str]], owner: str,
           extra: Optional[dict] = None,
           family_tokens: Optional[List[str]] = None) -> dict:
    role_list = _merge_roles(role, roles)
    entry = {
        "wrapper_class": cls,
        "model_type": model_type,
        "img_size": img_size,
        "weight_path_key": weight_path_key,
        "category": category,
        "role": role_list[0] if role_list else (role or ""),
        "roles": role_list,
        "tasks": [str(t) for t in (tasks or []) if t],
        "require_weights": bool(require_weights),
        "infer_tasks_from_weights": bool(infer_tasks_from_weights),
        "accepted_exts": [str(e).lower() for e in (accepted_exts or []) if e],
        "needs_model_type": _check_needs_model_type(cls),
        #: 模型家族 token：自定义权重名里出现这些 token 时归到本条目所属 category。
        #: 由模型声明（内置/插件）提供，用于替代 ModelFactory 里写死的家族表。
        "family_tokens": [str(t).strip().lower() for t in (family_tokens or []) if str(t).strip()],
        "owner": owner,
    }
    # 清单里额外的后端声明（backend / endpoint / weights / serverClass …）原样保留，
    # 但只用 setdefault：插件不能借 extra 篡改 wrapper_class / owner 这类注册表自有键。
    for key, value in (extra or {}).items():
        entry.setdefault(key, value)
    return entry


def register_model(
    *model_types: str,
    img_size: int = 640,
    weight_path_key: Optional[str] = None,
    category: Optional[str] = None,
    role: str = "example",
    roles: Optional[List[str]] = None,
    tasks: Optional[List[str]] = None,
    require_weights: bool = False,
    infer_tasks_from_weights: bool = False,
    accepted_exts: Optional[List[str]] = None,
    family_tokens: Optional[List[str]] = None,
):
    """
    Decorator that registers a wrapper class for one or more model type names.

    Args:
        *model_types: One or more model type names (e.g. "sam_onnx_b", "mobilesam_onnx").
        img_size: Default image size for this model type.
        weight_path_key: Key(s) passed to path_resolver.get_path() to resolve the weight
            file path. For multi-path models (ONNX encoder+decoder, TRT), use comma-separated
            key names. If None, weight_path must be supplied at creation time.
        category: Category string for custom model registration mapping.
            If None, uses the first model_type as the category key.
        role: Legacy single role ("interactive", "example", "plain", ...).
        roles: Multiple roles this type can serve (preferred over role).
        tasks: Task types this type can handle (det/seg/obb/kpt/cls/caption/...).
        require_weights: True when the type has no builtin weights and users must
            add an instance with an explicit weight file (e.g. sam_b).
        infer_tasks_from_weights: True when the effective tasks depend on the weight
            file (read from the checkpoint on add).
        accepted_exts: Allowed weight file extensions for instances of this type.
        family_tokens: 模型家族 token（如 "sam3"）；按模型名推测类别时优先匹配。
    """
    def decorator(cls):
        cat = category or model_types[0]
        for mt in model_types:
            _registry[mt] = _entry(
                cls, mt, img_size, weight_path_key, cat, role, roles, tasks,
                require_weights, infer_tasks_from_weights, accepted_exts, "core",
                family_tokens=family_tokens,
            )
        return cls
    return decorator


def register_wrapper(cls, *model_types, img_size: int = 640,
                     weight_path_key: Optional[str] = None,
                     category: Optional[str] = None,
                     role: Optional[str] = None,
                     roles: Optional[List[str]] = None,
                     tasks: Optional[List[str]] = None,
                     require_weights: bool = False,
                     infer_tasks_from_weights: bool = False,
                     accepted_exts: Optional[List[str]] = None,
                     owner: str = "core",
                     extra: Optional[dict] = None,
                     family_tokens: Optional[List[str]] = None) -> bool:
    """以编程方式登记一个 wrapper 类（供插件模型的 models 贡献点使用）。

    与 @register_model 不同，这里带 owner：owner="core" 为内置，其余为插件，
    卸载插件时可用 unregister_owner() 一键回收。内置条目（owner="core"）不会被插件覆盖。
    """
    if not model_types:
        print("[ModelRegistry] register_wrapper 需要至少一个 model_type")
        return False
    cat = category or model_types[0]
    registered = []
    for mt in model_types:
        existing = _registry.get(mt)
        if existing is not None and existing.get("owner", "core") != owner:
            print("[ModelRegistry] 跳过 model_type %r：已被 %s 占用"
                  % (mt, existing.get("owner", "core")))
            continue
        _registry[mt] = _entry(
            cls, mt, img_size, weight_path_key, cat, role, roles, tasks,
            require_weights, infer_tasks_from_weights, accepted_exts, owner,
            extra, family_tokens=family_tokens,
        )
        registered.append(mt)
    if registered:
        _owners.setdefault(owner, set()).update(registered)
    return bool(registered)


def unregister_owner(owner: str) -> int:
    """回收某个 owner 登记的全部 model_type（owner="core" 不允许回收）。"""
    if owner == "core":
        return 0
    keys = _owners.pop(owner, set())
    removed = 0
    for mt in list(keys):
        entry = _registry.get(mt)
        if entry is not None and entry.get("owner", "core") == owner:
            _registry.pop(mt, None)
            removed += 1
    return removed


def types_of_owner(owner: str) -> List[str]:
    """某个 owner（插件 id）当前登记的 model_type 列表。

    需要在 unregister_owner() 之前调用：回收时 _owners 里该 owner 的记录会被
    整体 pop，之后就只能靠实例记录反推了。
    """
    return sorted(_owners.get((owner or "").strip(), set()))


def build_meta(name: str, **kwargs) -> dict:
    """供独立 command 注册使用的 ActionMeta 构造辅助（避免插件重复 import）。"""
    from core.common.action_registry import ActionMeta
    return ActionMeta(name=name, **kwargs)


def _check_needs_model_type(cls) -> bool:
    """Check if the wrapper class __init__ requires a model_type parameter."""
    sig = inspect.signature(cls.__init__)
    params = [p for p in sig.parameters if p != 'self']
    return len(params) > 0 and params[0] == 'model_type'


def get_registry() -> Dict[str, dict]:
    """Return the full registry dict."""
    return dict(_registry)
