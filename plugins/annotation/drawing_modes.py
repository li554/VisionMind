# SPDX-License-Identifier: MIT
"""绘制模式目录（`annotation.drawing_modes` 扩展点）。

一个「绘制模式」= 画布上的一种交互行为：点一下变关键点、拖一下变矩形、
连点三次变旋转框……以前这些模式是 core.common.drawing_modes.DrawingMode
里的 8 个硬编码整数，新增一种交互必须同时改内核枚举、画布 if/else 和工具表。

现在模式也是贡献点：

- 一个模式 = `DrawingModeSpec(id, label, value, behavior, ...)`；
- `behavior` 指向内核提供的「交互族」（edit/rect/ai_rect/roi/polygon/obb/
  point/sam），画布按族分派绘制逻辑，插件不需要重写鼠标与绘制代码；
- 内置 8 个模式的 value 与 DrawingMode 常量一一对应，旧数据保持兼容；
- 插件贡献的模式如果不给 value，自动分配 >= 100 的数值；
- 工具目录（annotation.tools）的 `mode` 字段可以引用模式 id 或 DrawingMode
  枚举名，两种写法都解析。

约束：插件只能复用已有交互族。新增一族交互（例如画直线）仍然需要内核
实现新的鼠标/绘制分支，本扩展点不负责注入任意绘制代码。
"""
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.common.drawing_modes import DrawingMode

#: 扩展点完整 id（ctx.declare_extension_point("drawing_modes") 返回同一个值）
MODE_POINT = "annotation.drawing_modes"

#: 内核提供的交互族：behavior id -> 说明。画布按族分派，不按模式 id 分派。
BEHAVIORS: Dict[str, str] = {
    "edit": "编辑（选中 / 拖拽已有标注）",
    "rect": "拖拽矩形框",
    "ai_rect": "拖拽矩形框并触发 AI",
    "roi": "拖拽设置持久 ROI",
    "polygon": "逐点绘制多边形",
    "obb": "三次点击旋转框",
    "point": "点击追加关键点",
    "sam": "SAM 正负样本点交互分割",
}

_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")

#: 插件贡献模式的 value 起点（内置占用 0-7）
AUTO_VALUE_BASE = 100


@dataclass
class DrawingModeSpec:
    """一种画布交互模式。"""

    id: str
    label: str
    #: 模式数值；None 表示由目录自动分配（>= AUTO_VALUE_BASE）。内置模式显式给出
    #: （edit 的 0 是合法值，不能与「未填」混为一谈）。
    value: Optional[int] = None
    #: 交互族 id，必须是 BEHAVIORS 的键
    behavior: str = "edit"
    tooltip: str = ""
    #: AppIcon 属性名，界面层解析
    icon: str = ""
    shortcut: str = ""
    order: int = 100
    owner: str = "annotation"
    live: bool = True

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "value": self.value,
            "behavior": self.behavior,
            "tooltip": self.tooltip,
            "icon": self.icon,
            "shortcut": self.shortcut,
            "order": self.order,
            "owner": self.owner,
            "live": self.live,
        }


#: 内置 8 个模式（value / id 与 core.common.drawing_modes.DrawingMode 一致）
BUILTIN_MODES: List[DrawingModeSpec] = [
    DrawingModeSpec("edit", "编辑模式", DrawingMode.EDIT, "edit",
                    "编辑模式 (E/6)", "CURSOR", "E", 10),
    DrawingModeSpec("rect", "矩形标注", DrawingMode.RECT, "rect",
                    "矩形标注 (R/3)", "RECT", "R", 20),
    DrawingModeSpec("polygon", "多边形标注", DrawingMode.POLYGON, "polygon",
                    "多边形标注 (P/4)", "POLYGON", "P", 30),
    DrawingModeSpec("sam", "智能分割", DrawingMode.SAM, "sam",
                    "智能分割 (Q/1)", "POINT", "Q", 40),
    DrawingModeSpec("obb", "旋转检测", DrawingMode.OBB, "obb",
                    "旋转检测 (X/5)", "OBB", "X", 50),
    DrawingModeSpec("roi", "ROI 区域选择", DrawingMode.ROI, "roi",
                    "ROI 区域选择 (S/7)", "ROI", "S", 60),
    DrawingModeSpec("ai_rect", "AI 矩形框工具", DrawingMode.AI_RECT, "ai_rect",
                    "AI 矩形框工具 (W/2)", "AI_RECT", "W", 70),
    DrawingModeSpec("point", "关键点标注", DrawingMode.POINT, "point",
                    "关键点标注 (K/8)", "KEYPOINT", "K", 80),
]


def _pick(payload: Any, name: str, default: Any = None) -> Any:
    """从 dataclass 或 dict 里取字段，两种载荷写法等价。"""
    if isinstance(payload, dict):
        return payload.get(name, default)
    return getattr(payload, name, default)


def _validate_mode(payload: Any) -> Optional[str]:
    """扩展点贡献校验：返回错误文案，None 表示合法。"""
    mode_id = str(_pick(payload, "id", "") or "").strip()
    if not mode_id:
        return "缺少模式 id"
    if not _ID_RE.match(mode_id):
        return "模式 id 只能是小写字母、数字、下划线，且以字母开头"
    if not str(_pick(payload, "label", "") or "").strip():
        return "缺少 label"
    behavior = str(_pick(payload, "behavior", "edit") or "edit")
    allowed = set(BEHAVIORS)
    try:
        from plugins.annotation import behaviors as annotation_behaviors
        allowed.update(annotation_behaviors.behavior_ids())
    except Exception:  # noqa: BLE001
        pass
    if behavior not in allowed:
        return "未知的交互族：%s（可选：%s；插件可通过 annotation.drawing_behaviors 注册新交互）" % (
            behavior, ", ".join(sorted(allowed)))
    value = _pick(payload, "value", None)
    if value is not None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            return "value 必须是整数"
        if value < 0:
            return "value 不能为负数"
    return None


def declare(ctx) -> str:
    """向宿主声明 `annotation.drawing_modes` 扩展点（插件 on_load 调用一次）。"""
    from core.extension_points import ExtensionContract
    return ctx.declare_extension_point(
        "drawing_modes", title="绘制模式", kind="item", multi=True, order=4,
        purpose="画布交互模式目录：每种模式声明它复用的交互族，画布按族分派。",
        registration=("label", "behavior", "value", "tooltip", "icon",
                      "shortcut", "order", "live"),
        key_domain="模式 id，跨插件唯一（内置 edit/rect/polygon/sam/obb/roi/ai_rect/point）",
        replace_risk="同 id 覆盖内置模式；value 与其它模式冲突的条目会被忽略",
        contract=ExtensionContract(unique_ids=True, allow_override=True,
                                   validate=_validate_mode),
    )


def contribute_builtin(ctx) -> None:
    """把内置 8 个模式贡献进扩展点（重复调用幂等）。"""
    for spec in BUILTIN_MODES:
        ctx.contribute(MODE_POINT, spec.id, spec, order=spec.order,
                       meta={"builtin": True})


def _entries(ctx=None) -> List[Any]:
    """扩展点条目：优先用插件 ctx，退回复到全局注册表。"""
    try:
        if ctx is not None:
            return list(ctx.extension_items(MODE_POINT))
        from core.extension_points import extension_points
        return list(extension_points.items(MODE_POINT))
    except Exception:  # noqa: BLE001
        return []


def _spec_from_entry(entry, fallback: Optional[DrawingModeSpec] = None) -> DrawingModeSpec:
    p = entry.payload
    value = _pick(p, "value", None)
    if value is not None:
        try:
            value = int(value)
        except (TypeError, ValueError):
            value = None
    return DrawingModeSpec(
        id=entry.item_id,
        label=str(_pick(p, "label", "") or ""),
        value=value,
        behavior=str(_pick(p, "behavior", "edit") or "edit"),
        tooltip=str(_pick(p, "tooltip", "") or ""),
        icon=str(_pick(p, "icon", "") or ""),
        shortcut=str(_pick(p, "shortcut", "") or ""),
        order=int(entry.order),
        owner=entry.owner,
        live=bool(_pick(p, "live", True)),
    )


def modes(ctx=None) -> List[DrawingModeSpec]:
    """当前模式目录（内置 + 扩展点贡献）。

    扩展点里与内置同 id 的条目覆盖内置；value 未填的条目自动分配
    >=AUTO_VALUE_BASE 的数值；value 与其它模式冲突的条目被忽略（打印告警）。
    """
    entries = {e.item_id: e for e in _entries(ctx)}
    merged: List[DrawingModeSpec] = []
    for spec in BUILTIN_MODES:
        entry = entries.pop(spec.id, None)
        merged.append(_spec_from_entry(entry) if entry is not None else spec)
    for entry in entries.values():
        spec = _spec_from_entry(entry)
        if spec.id:
            merged.append(spec)

    merged.sort(key=lambda s: (s.order, s.id))
    used = {s.value for s in merged if s.value is not None}
    next_value = max([AUTO_VALUE_BASE - 1] + list(used)) + 1
    for spec in merged:
        if spec.value is None:
            while next_value in used:
                next_value += 1
            spec.value = next_value
            used.add(next_value)
            next_value += 1

    seen: Dict[int, str] = {}
    out: List[DrawingModeSpec] = []
    for spec in merged:
        owner = seen.get(spec.value)
        if owner is not None:
            print("[DrawingModes] 绘制模式 value 冲突：%s 与 %s 都使用 %s，忽略后者"
                  % (owner, spec.id, spec.value))
            continue
        seen[spec.value] = spec.id
        out.append(spec)
    out.sort(key=lambda s: (s.order, s.id))
    return out


def mode(ctx=None, mode_id: str = "") -> Optional[DrawingModeSpec]:
    """按模式 id 取模式；不存在返回 None。"""
    wanted = str(mode_id or "").strip().lower()
    for spec in modes(ctx):
        if spec.id == wanted:
            return spec
    return None


def mode_by_value(ctx=None, value=None) -> Optional[DrawingModeSpec]:
    """按数值取模式；不存在返回 None。"""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    for spec in modes(ctx):
        if spec.value == value:
            return spec
    return None


def mode_ids(ctx=None) -> List[str]:
    return [spec.id for spec in modes(ctx)]


def behavior_of(value, ctx=None) -> str:
    """数值 -> 交互族 id。

    未知数值（例如插件贡献的模式在目录尚未加载时）回落到内置映射，
    再不行按 "edit" 处理：宁可只读，也不误触绘制。
    """
    spec = mode_by_value(ctx, value)
    if spec is not None:
        return spec.behavior
    builtin = {
        DrawingMode.EDIT: "edit",
        DrawingMode.RECT: "rect",
        DrawingMode.POLYGON: "polygon",
        DrawingMode.SAM: "sam",
        DrawingMode.OBB: "obb",
        DrawingMode.ROI: "roi",
        DrawingMode.AI_RECT: "ai_rect",
        DrawingMode.POINT: "point",
    }
    try:
        return builtin.get(int(value), "edit")
    except (TypeError, ValueError):
        return "edit"


def resolve_ref(ref, ctx=None) -> Optional[int]:
    """把「模式 id」或「DrawingMode 枚举名」解析为模式数值。"""
    text = str(ref or "").strip()
    if not text:
        return None
    spec = mode(ctx, text.lower())
    if spec is not None:
        return spec.value
    value = getattr(DrawingMode, text.upper(), None)
    return value if isinstance(value, int) else None


__all__ = [
    "AUTO_VALUE_BASE",
    "BEHAVIORS",
    "BUILTIN_MODES",
    "DrawingModeSpec",
    "MODE_POINT",
    "behavior_of",
    "contribute_builtin",
    "declare",
    "mode",
    "mode_by_value",
    "mode_ids",
    "modes",
    "resolve_ref",
]
