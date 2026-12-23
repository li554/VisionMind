# SPDX-License-Identifier: MIT
"""标注工具目录（`annotation.tools` 扩展点）。

为什么需要这一层
----------------
工具栏以前把「有哪些工具」写死在四处（DrawingMode.TOOL_ORDER、
AnnotationInterface.mode_buttons、AnnotationQmlBridge._MODE_ATTRS、
core/common/drawing_tools.py 的 DRAWING_BUTTONS），新增任务类型或插件想
加一个工具必须改代码，还容易漏改。

现在工具是一个贡献点：一个工具 = 一个按钮 + 一种画布模式 + 一类形状。
- 标注插件在 on_load 里贡献 8 个内置工具；
- 其他插件可以用 `ctx.contribute("annotation.tools", tool_id, ToolSpec(...))`
  追加工具（id 与内置不同即可，界面自动出现按钮）；
- 任务声明的 `annotation.modes` 引用工具 id，profile 按工具目录校验。

约束
----
- 工具必须复用已有的 `DrawingMode`；本轮不开放新画布交互模式（新绘制行为
  需要内核新增枚举，另立扩展点）。
- 本模块是纯函数层，不 import Qt，便于无界面测试。
"""
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.common.drawing_modes import DrawingMode

#: 扩展点完整 id（ctx.declare_extension_point("tools") 返回同一个值）
TOOL_POINT = "annotation.tools"

#: 内置工具顺序（与 DrawingMode.TOOL_ORDER / 工具栏顺序一致）
BUILTIN_ORDER = (20, 30, 40, 50, 60, 70, 80, 90)


@dataclass
class ToolSpec:
    """一个可切换的标注工具。"""

    id: str
    label: str
    tooltip: str = ""
    #: AppIcon 属性名（如 "RECT"、"POINT"），界面层解析；空则用默认圆点
    icon: str = ""
    #: DrawingMode 的枚举名（如 "RECT"、"POINT"）；必须是已有模式
    mode: str = "EDIT"
    #: 该工具产出的 shape kind（见 core.common.drawing_tools.SHAPE_KINDS）；可空
    shape_kinds: List[str] = field(default_factory=list)
    shortcut: str = ""
    order: int = 100
    owner: str = "core"
    #: 是否占一条画布绑定（预留；当前全部工具都占）
    live: bool = True

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "tooltip": self.tooltip,
            "icon": self.icon,
            "mode": self.mode,
            "shape_kinds": list(self.shape_kinds),
            "shortcut": self.shortcut,
            "order": self.order,
            "owner": self.owner,
            "live": self.live,
        }


#: 标注插件贡献的 8 个内置工具（与旧工具栏一一对应）
BUILTIN_TOOLS: List[ToolSpec] = [
    ToolSpec("sam", "AI 点工具", "AI 点工具 (Q/1)", "POINT", "SAM", ["mask"], "Q", 20,
             owner="annotation"),
    ToolSpec("ai_rect", "AI 矩形框工具", "AI 矩形框工具 (W/2)", "AI_RECT", "AI_RECT",
             ["mask"], "W", 30, owner="annotation"),
    ToolSpec("rect", "矩形标注", "矩形标注 (R/3)", "RECT", "RECT", ["rectangle"], "R", 40,
             owner="annotation"),
    ToolSpec("poly", "多边形标注", "多边形标注 (P/4)", "POLYGON", "POLYGON",
             ["polygon", "mask"], "P", 50, owner="annotation"),
    ToolSpec("obb", "旋转检测", "旋转检测 (X/5)", "OBB", "OBB", ["rotation"], "X", 60,
             owner="annotation"),
    ToolSpec("point", "关键点标注", "关键点标注 (K/8)", "KEYPOINT", "POINT", ["point"], "K", 70,
             owner="annotation"),
    ToolSpec("edit", "编辑模式", "编辑模式 (E/6)", "CURSOR", "EDIT",
             ["rectangle", "polygon", "rotation", "point"], "E", 80, owner="annotation"),
    ToolSpec("roi", "ROI 区域选择", "ROI 区域选择 (S/7)", "ROI", "ROI", ["rectangle"], "S", 90,
             owner="annotation"),
]


def _pick(payload: Any, name: str, default: Any = None) -> Any:
    """从 dataclass 或 dict 里取字段，两种载荷写法等价。"""
    if isinstance(payload, dict):
        return payload.get(name, default)
    return getattr(payload, name, default)


def _validate_tool(payload: Any) -> Optional[str]:
    """扩展点贡献校验：返回错误文案，None 表示合法。"""
    import re

    tool_id = str(_pick(payload, "id", "") or "").strip()
    if not tool_id:
        return "缺少工具 id"
    if not re.match(r"^[a-z][a-z0-9_]*$", tool_id):
        return "工具 id 只能是小写字母、数字、下划线，且以字母开头"
    if not str(_pick(payload, "label", "") or "").strip():
        return "缺少 label"
    mode = str(_pick(payload, "mode", "EDIT") or "EDIT")
    value = getattr(DrawingMode, mode, None)
    if not isinstance(value, int):
        # 也允许写模式目录里的 id（含插件贡献的新模式，如 "line_mode"）。
        try:
            from plugins.annotation import drawing_modes as annotation_modes
            value = annotation_modes.resolve_ref(mode)
        except Exception:  # noqa: BLE001
            value = None
    if not isinstance(value, int):
        return "未知的绘制模式：%s" % mode
    try:
        from core.common.drawing_tools import SHAPE_KINDS
        kinds = _pick(payload, "shape_kinds", []) or []
        if not isinstance(kinds, (list, tuple)):
            return "shape_kinds 必须是列表"
        for kind in kinds:
            if str(kind) not in SHAPE_KINDS:
                return "未知的 shape kind：%s" % kind
    except Exception:  # noqa: BLE001
        pass
    return None


def declare(ctx) -> str:
    """向宿主声明 `annotation.tools` 扩展点（插件 on_load 调用一次）。"""
    from core.extension_points import ExtensionContract
    return ctx.declare_extension_point(
        "tools", title="标注工具", kind="item", multi=True, order=5,
        purpose="工具栏按钮与工具语义：一个工具 = 一个按钮 + 一种画布模式 + 一类形状。",
        registration=("label", "tooltip", "icon", "mode", "shape_kinds",
                      "shortcut", "order", "live"),
        key_domain="工具 id，跨插件唯一（内置 sam/ai_rect/rect/poly/obb/point/edit/roi）",
        replace_risk="同 id 覆盖本插件旧工具；跨插件同 id 被拒绝",
        contract=ExtensionContract(unique_ids=True, allow_override=True,
                                   validate=_validate_tool),
    )


def contribute_builtin(ctx) -> None:
    """把内置 8 个工具贡献进扩展点（重复调用幂等）。"""
    for spec in BUILTIN_TOOLS:
        ctx.contribute(TOOL_POINT, spec.id, spec, order=spec.order,
                       meta={"builtin": True})


def _entries(ctx=None) -> List[Any]:
    """扩展点条目：优先用插件 ctx，退回复到全局注册表。"""
    try:
        if ctx is not None:
            return list(ctx.extension_items(TOOL_POINT))
        from core.extension_points import extension_points
        return list(extension_points.items(TOOL_POINT))
    except Exception:  # noqa: BLE001
        return []


def _spec_from_entry(entry, fallback: Optional[ToolSpec] = None) -> ToolSpec:
    p = entry.payload
    return ToolSpec(
        id=entry.item_id,
        label=str(_pick(p, "label", "") or ""),
        tooltip=str(_pick(p, "tooltip", "") or ""),
        icon=str(_pick(p, "icon", "") or ""),
        mode=str(_pick(p, "mode", "EDIT") or "EDIT"),
        shape_kinds=list(_pick(p, "shape_kinds", []) or []),
        shortcut=str(_pick(p, "shortcut", "") or ""),
        order=int(entry.order),
        owner=entry.owner,
        live=bool(_pick(p, "live", True)),
    )


def tools(ctx=None) -> List[ToolSpec]:
    """当前工具目录（内置 + 扩展点贡献，按 order 排序）。

    扩展点里与内置同 id 的条目覆盖内置（允许第三方替换内置工具的实现，
    例如换图标）；其余条目按 order 追加。
    """
    entries = {e.item_id: e for e in _entries(ctx)}
    merged: List[ToolSpec] = []
    for spec in BUILTIN_TOOLS:
        entry = entries.pop(spec.id, None)
        merged.append(_spec_from_entry(entry) if entry is not None else spec)
    for entry in entries.values():
        spec = _spec_from_entry(entry)
        if spec.id:
            merged.append(spec)
    merged.sort(key=lambda s: s.order)
    return merged


def tool(ctx=None, tool_id: str = "") -> Optional[ToolSpec]:
    """按 id 取工具；不存在返回 None。"""
    for spec in tools(ctx):
        if spec.id == str(tool_id).strip().lower():
            return spec
    return None


def tool_ids(ctx=None) -> List[str]:
    return [spec.id for spec in tools(ctx)]


def resolve_mode(tool_id: str, ctx=None) -> Optional[int]:
    """工具 id -> 绘制模式值；未知工具返回 None。

    `ToolSpec.mode` 可以写模式 id（"point"），也可以写 DrawingMode 枚举名
    （"POINT"）；两者都先查 `annotation.drawing_modes` 目录，再回落枚举。
    """
    spec = tool(ctx, tool_id)
    if spec is None:
        return None
    try:
        from plugins.annotation import drawing_modes as annotation_modes
        value = annotation_modes.resolve_ref(spec.mode, ctx)
    except Exception:  # noqa: BLE001
        value = None
    if value is None:
        value = getattr(DrawingMode, str(spec.mode).upper(), None)
    return value if isinstance(value, int) else None


__all__ = [
    "BUILTIN_ORDER",
    "BUILTIN_TOOLS",
    "TOOL_POINT",
    "ToolSpec",
    "contribute_builtin",
    "declare",
    "resolve_mode",
    "tool",
    "tool_ids",
    "tools",
]
