# SPDX-License-Identifier: MIT
"""标注插件对外声明的扩展点（纯 Python，不依赖 Qt）。

谁可以被扩展，由这个插件自己决定
--------------------------------
过去这套东西住在内核：core/common/annotation_consumers.py 与
annotation_extensions.py 是两个模块级单例，core/plugin_manager.py 再加八个
register_annotation_* 转接方法。结果是任何插件想往标注界面加东西，都必须
改内核代码。

现在标注插件在 on_load 里声明四个扩展点，其他插件用同一套通用 API
（ctx.contribute）贡献条目，内核完全不知道"标注"这回事：

    annotation.consumers   一键标注入口（把模型能力变成标注结果）
    annotation.actions     菜单/工具栏动作
    annotation.hooks       标注生命周期回调（hook 类，按事件派发）
    annotation.panels      右侧扩展面板

载荷类型（ConsumerSpec / AnnotationAction / AnnotationPanel）归本插件所有，
但贡献方不需要 import 它们——直接给 dict 也能用，读取方通过 _pick 归一化。
"""
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from core.extension_points import ExtensionContract, extension_points

#: 扩展点完整 id（插件 id 作前缀，declare 时自动拼）
POINT_CONSUMERS = "annotation.consumers"
POINT_ACTIONS = "annotation.actions"
POINT_HOOKS = "annotation.hooks"
POINT_PANELS = "annotation.panels"

#: 支持的生命周期事件
HOOK_EVENTS = (
    "image_opened",
    "annotation_finished",
    "selection_changed",
    "project_loaded",
)

#: scope 合法取值：current=只处理当前图片；all=只批量；both=两者都有
SCOPES = ("current", "all", "both")


@dataclass
class ConsumerSpec:
    """一个标注消费点。"""

    id: str
    label: str
    executor: Callable[[dict], dict]
    scope: str = "both"
    #: 需要的模型能力（见 core.plugin_api.MODEL_CAPABILITIES）；None 表示与模型无关
    required_capability: Optional[str] = None
    order: int = 100
    description: str = ""
    icon: str = ""
    owner: str = "core"
    #: 限定任务类型（None=不限）
    task_types: Optional[List[str]] = None
    #: 该消费点输出的是哪种结果：annotations（默认，走通用标注归一化）或自定义 kind
    result_kind: str = "annotations"

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "scope": self.scope,
            "requiredCapability": self.required_capability,
            "order": self.order,
            "description": self.description,
            "icon": self.icon,
            "owner": self.owner,
            "taskTypes": list(self.task_types or []),
            "resultKind": self.result_kind,
        }


@dataclass
class AnnotationAction:
    """一个标注界面动作。"""

    id: str
    title: str
    handler: Callable[[], Any]
    #: 非空时放进「标注」菜单下的同名子菜单；空则直接挂在「标注」菜单末尾。
    menu: str = ""
    order: int = 100
    shortcut: Optional[str] = None
    toolbar: bool = False
    tooltip: str = ""
    owner: str = "core"
    #: 可选可用性判定：callable() -> bool
    enabled: Optional[Callable[[], bool]] = None


@dataclass
class AnnotationPanel:
    """一个右侧扩展面板。"""

    id: str
    title: str
    builder: Callable[[], Any]
    area: str = "right"
    order: int = 100
    owner: str = "core"


# ----------------------------------------------------------------------
# 载荷归一化：dataclass 与 dict 两种写法都能读
# ----------------------------------------------------------------------

def _pick(payload: Any, name: str, default: Any = None) -> Any:
    """从 dataclass 或 dict 里取字段，两种载荷写法等价。"""
    if isinstance(payload, dict):
        return payload.get(name, default)
    return getattr(payload, name, default)


def _validate_consumer(payload: Any) -> Optional[str]:
    if not callable(_pick(payload, "executor")):
        return "executor 不可调用"
    if not str(_pick(payload, "label", "") or "").strip():
        return "缺少 label"
    scope = str(_pick(payload, "scope", "both") or "both")
    if scope not in SCOPES:
        return "scope 只能是 %s" % "/".join(SCOPES)
    return None


def _validate_action(payload: Any) -> Optional[str]:
    if not callable(_pick(payload, "handler")):
        return "handler 不可调用"
    if not str(_pick(payload, "title", "") or "").strip():
        return "缺少 title"
    return None


def _validate_panel(payload: Any) -> Optional[str]:
    if not callable(_pick(payload, "builder")):
        return "builder 不可调用"
    if not str(_pick(payload, "title", "") or "").strip():
        return "缺少 title"
    return None


def _validate_hook(payload: Any) -> Optional[str]:
    if not callable(payload):
        return "回调不可调用"
    return None


# ----------------------------------------------------------------------
# 声明扩展点（插件 on_load 调用一次）
# ----------------------------------------------------------------------

def declare(ctx) -> Dict[str, str]:
    """向宿主声明四个扩展点，返回 {短名: 完整 id}。

    由 plugins/annotation/plugin.py 的 on_load 调用；重复声明是幂等的
    （宿主会覆盖同名声明并保留已有条目）。
    """
    ids: Dict[str, str] = {}
    ids["consumers"] = ctx.declare_extension_point(
        "consumers", title="一键标注入口",
        purpose="把模型能力变成标注结果的入口：选模型 → 跑一遍 → 出标注。",
        registration=("label", "executor", "scope", "required_capability",
                      "order", "description", "icon", "task_types", "result_kind"),
        key_domain="消费点 id；内置 text/example/model，第三方用自己的名字",
        replace_risk="同 id 会覆盖本插件旧条目；跨插件同 id 会被拒绝",
        contract=ExtensionContract(unique_ids=True, allow_override=True,
                                   validate=_validate_consumer),
        order=10)
    ids["actions"] = ctx.declare_extension_point(
        "actions", title="标注界面动作",
        purpose="在标注界面的菜单或工具栏里出现的可点击动作。",
        registration=("title", "handler", "menu", "order", "shortcut",
                      "toolbar", "tooltip", "enabled"),
        key_domain="动作 id，跨插件唯一",
        replace_risk="同 id 会覆盖本插件旧动作；handler 不可调用会被拒绝",
        contract=ExtensionContract(allow_override=True, validate=_validate_action),
        order=20)
    ids["panels"] = ctx.declare_extension_point(
        "panels", title="标注扩展面板",
        purpose="挂在标注界面侧边或底部的扩展面板，由构建函数自己画。",
        registration=("title", "builder", "area", "order"),
        key_domain="面板 id，跨插件唯一",
        replace_risk="同 id 会覆盖本插件旧面板",
        contract=ExtensionContract(allow_override=True, validate=_validate_panel),
        order=30)
    ids["hooks"] = ctx.declare_extension_point(
        "hooks", kind="hook", title="标注生命周期回调",
        purpose="在打开图片、标注完成等时机通知其他插件。",
        key_domain="事件名，取值见 HOOK_EVENTS",
        replace_risk="回调抛异常只记问题，不影响其他回调",
        contract=ExtensionContract(unique_ids=True, allow_override=True,
                                   validate=_validate_hook, events=HOOK_EVENTS),
        order=40)
    return ids


# ----------------------------------------------------------------------
# 读取侧：把扩展点条目变成界面/服务直接可用的形状
# ----------------------------------------------------------------------

def consumer_view(entry) -> dict:
    """条目 -> 消费点字典（键名与旧 ConsumerSpec.as_dict 一致，便于界面复用）。"""
    p = entry.payload
    return {
        "id": entry.item_id,
        "label": _pick(p, "label", ""),
        "scope": _pick(p, "scope", "both"),
        "requiredCapability": _pick(p, "required_capability"),
        "order": entry.order,
        "description": _pick(p, "description", ""),
        "icon": _pick(p, "icon", ""),
        "owner": entry.owner,
        "taskTypes": list(_pick(p, "task_types") or []),
    }


def action_view(entry) -> dict:
    p = entry.payload
    return {
        "id": entry.item_id,
        "title": _pick(p, "title", ""),
        "handler": _pick(p, "handler"),
        "menu": _pick(p, "menu", ""),
        "order": entry.order,
        "shortcut": _pick(p, "shortcut"),
        "toolbar": bool(_pick(p, "toolbar", False)),
        "tooltip": _pick(p, "tooltip", ""),
        "owner": entry.owner,
        "enabled": _pick(p, "enabled"),
    }


def panel_view(entry) -> dict:
    p = entry.payload
    return {
        "id": entry.item_id,
        "title": _pick(p, "title", ""),
        "builder": _pick(p, "builder"),
        "area": _pick(p, "area", "right") or "right",
        "order": entry.order,
        "owner": entry.owner,
    }


def consumer_spec(entry) -> ConsumerSpec:
    """条目 -> ConsumerSpec（贡献方给 dict 时也照样物化）。"""
    p = entry.payload
    return ConsumerSpec(
        id=entry.item_id,
        label=_pick(p, "label", ""),
        executor=_pick(p, "executor"),
        scope=_pick(p, "scope", "both") or "both",
        required_capability=_pick(p, "required_capability"),
        order=entry.order,
        description=_pick(p, "description", "") or "",
        icon=_pick(p, "icon", "") or "",
        owner=entry.owner,
        task_types=list(_pick(p, "task_types") or []) or None,
        result_kind=str(_pick(p, "result_kind", "annotations") or "annotations"),
    )


def action_spec(entry) -> AnnotationAction:
    p = entry.payload
    return AnnotationAction(
        id=entry.item_id,
        title=_pick(p, "title", "") or "",
        handler=_pick(p, "handler"),
        menu=_pick(p, "menu", "") or "",
        order=entry.order,
        shortcut=_pick(p, "shortcut"),
        toolbar=bool(_pick(p, "toolbar", False)),
        tooltip=_pick(p, "tooltip", "") or "",
        owner=entry.owner,
        enabled=_pick(p, "enabled"),
    )


def panel_spec(entry) -> AnnotationPanel:
    p = entry.payload
    return AnnotationPanel(
        id=entry.item_id,
        title=_pick(p, "title", "") or "",
        builder=_pick(p, "builder"),
        area=_pick(p, "area", "right") or "right",
        order=entry.order,
        owner=entry.owner,
    )


def consumers() -> List[ConsumerSpec]:
    """全部消费点（按 order 排序）。"""
    return [consumer_spec(e) for e in extension_points.items(POINT_CONSUMERS)]


def consumer(consumer_id: str) -> Optional[ConsumerSpec]:
    entry = extension_points.item(POINT_CONSUMERS, consumer_id)
    return consumer_spec(entry) if entry is not None else None


def actions() -> List[AnnotationAction]:
    return [action_spec(e) for e in extension_points.items(POINT_ACTIONS)]


def panels() -> List[AnnotationPanel]:
    return [panel_spec(e) for e in extension_points.items(POINT_PANELS)]


def hook_count(event: Optional[str] = None) -> int:
    return extension_points.count(POINT_HOOKS, event or "")


def availability(payload: Any, model_id: Optional[str] = None,
                 task_mode: Optional[str] = None) -> tuple:
    """返回 (可用?, 原因)，供界面置灰与 Agent 解释。

    payload 可以是 ConsumerSpec，也可以是贡献方给的 dict。
    """
    if not callable(_pick(payload, "executor")):
        return False, "消费点不存在或不可执行"
    task_types = _pick(payload, "task_types")
    if task_types and task_mode and task_mode not in task_types:
        return False, "仅支持任务类型 %s" % ", ".join(task_types)
    need = _pick(payload, "required_capability")
    if not need:
        return True, ""
    from core.plugin_api import MODEL_CAPABILITIES
    if need not in MODEL_CAPABILITIES:
        # 能力 id 是内核白名单；消费点声明了一个未登记的名字，永远不会
        # 有模型满足它。明确报"未定义"，避免被误读成"模型不支持"。
        return False, ("能力 id %r 未定义（可能拼写错误，见 "
                       "core.plugin_api.MODEL_CAPABILITIES）" % need)
    if not model_id:
        return False, "请先选择模型（需要能力 %s）" % need
    from core import model_api
    if need in model_api.capabilities_of(model_id):
        return True, ""
    return False, "模型 %s 不具备能力 %s" % (model_id, need)


def list_available(model_id: Optional[str] = None,
                   task_mode: Optional[str] = None) -> List[dict]:
    """列表视图：每个消费点附 available/reason（界面与 Agent 共用）。"""
    out: List[dict] = []
    for entry in extension_points.items(POINT_CONSUMERS):
        item = consumer_view(entry)
        ok, reason = availability(entry.payload, model_id, task_mode)
        item["available"] = ok
        item["reason"] = reason
        out.append(item)
    return out


def run(consumer_id: str, payload: Optional[dict] = None) -> dict:
    """执行一个消费点；不可用或执行失败都返回 {"status": "error", ...}。"""
    cid = (consumer_id or "").strip()
    entry = extension_points.item(POINT_CONSUMERS, cid)
    if entry is None:
        names = ", ".join(e.item_id for e in extension_points.items(POINT_CONSUMERS))
        return {"status": "error",
                "message": "未知的标注模式: %s（可用: %s）" % (cid, names or "无")}
    data = dict(payload or {})
    data.setdefault("consumer", cid)
    ok, reason = availability(entry.payload, data.get("model_id"),
                              data.get("task_type"))
    if not ok:
        return {"status": "error", "message": reason}
    executor = _pick(entry.payload, "executor")
    try:
        result = executor(data)
    except Exception as exc:  # noqa: BLE001
        return {"status": "error", "message": "消费点 %s 执行失败: %r" % (cid, exc)}
    return result if isinstance(result, dict) else {"status": "success", "result": result}


def subscribe(ctx, event: str, item_id: str, callback: Callable[[dict], Any],
              order: int = 100) -> bool:
    """订阅一个生命周期事件（供本插件内部与外部插件复用）。"""
    return ctx.contribute(POINT_HOOKS, item_id, callback, order=order,
                          meta={"event": event})


def emit(ctx, event: str, payload: Optional[dict] = None) -> List[Any]:
    """触发生命周期事件，返回各回调结果（异常只记问题不打断）。"""
    return ctx.emit_extension(POINT_HOOKS, event, payload)
