# SPDX-License-Identifier: MIT
"""任务类型 -> 标注界面行为（annotation profile）。

为什么需要这一层
----------------
标注界面过去把 seg/det/obb 三件套写死在代码里：按钮点击联动哪个任务、
保存时用哪个 shape_type、`set_task_mode` 允许哪些值。任务类型变成贡献点后，
这些行为必须由任务声明驱动，否则插件任务（contributes.taskTypes）注册进来
也无法在界面上正确工作。

声明方式
--------
`contributes.taskTypes[i].annotation` 全部字段可选：

    "annotation": {
        "modes": ["rect", "poly"],       // 可用绘制模式（= 绘制按钮 id）
        "defaultMode": "rect",           // 切换任务时默认选中的模式
        "drawEnabled": true,             // false = 该任务不支持绘制（只读/审核）
        "shapeType": {"rect": "rectangle", "poly": "polygon"},  // 模式 -> 保存的 shape_type
        "panels": ["label_list"],        // 预留：界面面板白名单
        "buttonTask": {"poly": "seg"}    // 按钮 -> 任务 id（点击按钮连带切任务）
    }

未声明时按 `shape_kinds` 推导（与 `core/common/drawing_tools.py` 同一套映射）；
未知任务一律放开（宁可多给，不可误禁）——与 drawing_tools 的取舍保持一致。

本模块是纯函数层，**不 import Qt**，便于无界面测试直接验证。
"""
from typing import Any, Dict, List, Optional

from core.common.drawing_tools import (
    BUTTON_SHAPE_TYPES,
    DEFAULT_SHAPE_KINDS,
    SHAPE_KINDS,
    shape_kinds_for,
)

#: 界面模式别名 -> 绘制按钮 id（DrawingMode 枚举名、shape_type 名都能进）
MODE_ALIASES: Dict[str, str] = {
    "rect": "rect", "rectangle": "rect", "box": "rect", "bbox": "rect",
    "poly": "poly", "polygon": "poly", "mask": "poly",
    "obb": "obb", "rotation": "obb", "rotated": "obb",
    # 关键点：point 是按钮 id，也是 labelme 的 shape_type
    "point": "point", "points": "point", "keypoint": "point",
    "keypoints": "point", "kpt": "point",
    # 图像级任务（分类/描述）：没有可绘制的形状，仅用于把模式名归一化
    "image": "image", "images": "image", "classify": "image",
    "classification": "image", "cls": "image", "caption": "image",
}

#: 按钮 -> 默认任务（内置任务的历史行为；目标任务不存在或按钮不可用时忽略）
DEFAULT_BUTTON_TASK: Dict[str, str] = {"rect": "det", "poly": "seg", "obb": "obb",
                                       "point": "kpt"}

#: 模式未知时的形状回落（历史实现：非旋转即多边形）
FALLBACK_SHAPE_TYPE = "polygon"

#: 可直接保存的 shape_type 全集
_ALL_SHAPE_TYPES = tuple(dict.fromkeys(
    st for sts in BUTTON_SHAPE_TYPES.values() for st in sts))

#: 绘制类 shape_type（用于「是否支持顶点/边编辑」等判断）；
#: point 也支持拖动单个关键点，因此纳入可编辑集合
_EDITABLE_SHAPE_TYPES = ("polygon", "mask", "rotation", "point")


def _task(task_id: Optional[str]) -> Any:
    """按 id 取任务定义；未知 id 返回 None。

    刻意不调用 `task_registry.normalize`：它会把未知任务回落成默认任务，
    那样「未知任务放开全部」就永远不会发生。
    """
    try:
        from core.common.task_registry import task_registry
        # 先做别名归一（detection -> det）：旧项目/旧 settings 里存的是长名，
        # 若直接 get 会把「已知任务的旧名」误判成「未注册任务」，进而放开全部
        # 绘制工具（曾经的实际 bug：检测项目能画旋转框与关键点）。
        tid = task_registry.canonical(task_id)
        if not tid:
            return None
        return task_registry.get(tid)
    except Exception:  # noqa: BLE001
        return None


def button_of(mode: Any) -> Optional[str]:
    """把 DrawingMode 枚举 / 字符串模式统一成绘制按钮 id；无法识别返回 None。"""
    if mode is None:
        return None
    name = getattr(mode, "name", None)
    text = name if isinstance(name, str) else str(mode)
    key = text.strip().lower()
    btn = MODE_ALIASES.get(key)
    if btn is not None:
        return btn
    # 工具目录里的扩展工具 id（例如第三方贡献的 cross_point）原样认。
    return key if key in _tool_ids() else None


# ----------------------------------------------------------------------
# 工具目录（annotation.tools 扩展点）
# ----------------------------------------------------------------------

def _tool(tool_id: str):
    """按 id 取工具目录里的 ToolSpec；插件未加载时回落内置工具。"""
    try:
        from plugins.annotation import tools as annotation_tools
        return annotation_tools.tool(None, tool_id)
    except Exception:  # noqa: BLE001
        return None


def _tool_ids() -> List[str]:
    """工具目录全部 id（插件未加载时回落内置 8 个）。"""
    try:
        from plugins.annotation import tools as annotation_tools
        return annotation_tools.tool_ids(None)
    except Exception:  # noqa: BLE001
        return ["sam", "ai_rect", "rect", "poly", "obb", "point", "edit", "roi"]


def _shape_tool_ids() -> List[str]:
    """会被任务收窄的「形状工具」id（矩形/多边形/旋转框/关键点四类）。

    通用工具（sam / ai_rect / edit / roi）不参与任务收窄，始终保留；
    第三方贡献的、复用形状交互族的工具会自动纳入。
    """
    shape_behaviors = {"rect", "polygon", "obb", "point"}
    try:
        from plugins.annotation import drawing_modes as annotation_modes
        from plugins.annotation import tools as annotation_tools
        return [spec.id for spec in annotation_tools.tools(None)
                if annotation_modes.behavior_of(annotation_tools.resolve_mode(spec.id))
                in shape_behaviors]
    except Exception:  # noqa: BLE001
        return ["rect", "poly", "obb", "point"]


def _shape_tools_for_task(task_id: Optional[str]) -> List[str]:
    """任务 shape_kinds 能覆盖到的形状工具（按工具目录顺序）。"""
    kinds = set(shape_kinds_for(task_id))
    out: List[str] = []
    for tid in _shape_tool_ids():
        spec = _tool(tid)
        if spec is not None and set(spec.shape_kinds) & kinds:
            out.append(tid)
    return out


def profile_for(task_id: Optional[str]) -> Dict[str, Any]:
    """任务的标注界面 profile（全部字段都有值，可直接消费）。"""
    task = _task(task_id)
    declared = dict(getattr(task, "annotation", None) or {})
    if task is None:
        modes = list(_shape_tool_ids())
    elif declared.get("modes"):
        valid = set(_shape_tool_ids())
        modes = [button_of(m) for m in declared["modes"]]
        modes = [m for m in dict.fromkeys(modes) if m and m in valid]
    else:
        modes = _shape_tools_for_task(task.id)

    draw_enabled = bool(declared.get("drawEnabled", True))
    if not draw_enabled:
        modes = []

    default_mode = declared.get("defaultMode")
    default_mode = button_of(default_mode) if default_mode else None
    if default_mode not in modes:
        default_mode = modes[0] if modes else None

    shape_map: Dict[str, str] = {}
    raw_map = declared.get("shapeType") or {}
    if isinstance(raw_map, dict):
        for key, value in raw_map.items():
            btn = button_of(key)
            if btn and isinstance(value, str) and value.strip():
                shape_map[btn] = value.strip()

    button_task: Dict[str, str] = {}
    raw_bt = declared.get("buttonTask") or {}
    if isinstance(raw_bt, dict):
        for key, value in raw_bt.items():
            btn = button_of(key)
            if btn and isinstance(value, str) and value.strip() and _task(value.strip()) is not None:
                button_task[btn] = value.strip()

    return {
        "task": getattr(task, "id", None),
        "declared": bool(declared),
        "modes": modes,
        "defaultMode": default_mode,
        "drawEnabled": draw_enabled,
        "shapeType": shape_map,
        "buttonTask": button_task,
        "panels": list(declared.get("panels") or []),
        "shapeKinds": shape_kinds_for(task.id) if task is not None else list(DEFAULT_SHAPE_KINDS),
    }


def visible_buttons_for(task_id: Optional[str]) -> Dict[str, bool]:
    """形状工具按钮的可用状态（`drawEnabled: false` 时全禁用）。

    键来自工具目录（不写死四个按钮），因此第三方贡献的形状工具同样会被
    任务声明收窄。
    """
    modes = set(profile_for(task_id)["modes"])
    return {btn: (btn in modes) for btn in _shape_tool_ids()}


def shape_type_for(task_id: Optional[str], mode: Any = None) -> str:
    """给定任务与绘制模式，返回应当保存的 shape_type。

    优先用任务声明的 `shapeType`，其次用 drawing_tools 的按钮默认映射，
    模式无法识别时回落多边形（保持历史行为）。

    图像级任务（`cls` / `caption`：`drawEnabled: false`）没有可绘制的形状，
    它们的 `modes` 会被清空、也不会走到 `on_annotation_finished` 的形状保存分支；
    这里保持返回 str 的历史签名（调用方据此选矩形/多边形/旋转），不做特例。
    """
    profile = profile_for(task_id)
    btn = button_of(mode)
    declared_map = profile["shapeType"]
    if btn is not None and declared_map.get(btn) in _ALL_SHAPE_TYPES:
        return declared_map[btn]
    if declared_map:
        # 任务显式声明了形状映射：任何未声明的模式都收敛到任务自己的形状，
        # 否则 det 任务里用 SAM 交互得到的 mask 会被存成 polygon（旧版会转矩形）。
        for candidate in declared_map.values():
            if candidate in _ALL_SHAPE_TYPES:
                return candidate
        for candidate in profile.get("shapeKinds") or ():
            if candidate in _ALL_SHAPE_TYPES:
                return candidate
    if btn is not None:
        # 工具目录里声明了 shape_kinds 的扩展工具（第三方贡献）按自己的形状保存。
        spec = _tool(btn)
        if spec is not None:
            for kind in spec.shape_kinds:
                if kind in _ALL_SHAPE_TYPES:
                    return kind
    if btn is None:
        default_btn = profile.get("defaultMode")
        btn = default_btn if default_btn in BUTTON_SHAPE_TYPES else None
    if btn is None:
        return FALLBACK_SHAPE_TYPE
    candidates = BUTTON_SHAPE_TYPES.get(btn, ())
    for candidate in candidates:
        if candidate in _ALL_SHAPE_TYPES:
            return candidate
    return FALLBACK_SHAPE_TYPE


def task_for_button(task_id: Optional[str], button: Any) -> Optional[str]:
    """点击某绘制按钮时应切换到的任务 id；None 表示不改变任务。

    声明了 `buttonTask` 的任务优先；否则退回内置默认（rect->det / poly->seg / obb->obb），
    但只有目标任务存在、且声明了该按钮时才生效 —— 避免把插件任务误切到无关任务。
    """
    btn = button_of(button)
    if btn is None:
        return None
    profile = profile_for(task_id)
    declared = profile["buttonTask"].get(btn)
    if declared:
        return declared if declared != getattr(_task(task_id), "id", None) else None
    fallback = DEFAULT_BUTTON_TASK.get(btn)
    if not fallback:
        return None
    if btn not in visible_buttons_for(fallback):
        # 目标任务的默认映射里没有这个按钮（例如 det 不该出现在 poly 上
        # 只是因为历史默认），此时不改任务。
        target_modes = set(profile_for(fallback)["modes"]) or set(_shape_tool_ids())
        if btn not in target_modes:
            return None
    current = getattr(_task(task_id), "id", None)
    return fallback if fallback != current else None


def modes_for(task_id: Optional[str]) -> List[str]:
    """任务可用的绘制模式（按界面顺序）。"""
    return list(profile_for(task_id)["modes"])


def default_mode_for(task_id: Optional[str]) -> Optional[str]:
    """任务默认绘制模式（无可用模式时为 None）。"""
    return profile_for(task_id)["defaultMode"]


def default_task_id() -> str:
    """当前注册表的默认任务（完全由任务注册表决定，缺失时返回空串）。"""
    try:
        from core.common.task_registry import task_registry
        return task_registry.default_task_id()
    except Exception:  # noqa: BLE001
        return ""


def task_ids(annotatable_only: bool = True) -> List[str]:
    """注册表中的任务 id 列表（默认只要可标注的）。"""
    try:
        from core.common.task_registry import task_registry
        return [t.id for t in task_registry.all()
                if not annotatable_only or getattr(t, "annotatable", True)]
    except Exception:  # noqa: BLE001
        return []


def editable_shape_types(task_id: Optional[str]) -> List[str]:
    """该任务支持顶点/边编辑的 shape_type。"""
    profile = profile_for(task_id)
    out: List[str] = []
    for btn in profile["modes"]:
        st = shape_type_for(task_id, btn)
        if st in _EDITABLE_SHAPE_TYPES and st not in out:
            out.append(st)
    return out


def describe(task_id: Optional[str]) -> Dict[str, Any]:
    """诊断信息（测试与调试用）。"""
    profile = profile_for(task_id)
    return {
        "task": profile["task"],
        "declared": profile["declared"],
        "modes": profile["modes"],
        "defaultMode": profile["defaultMode"],
        "drawEnabled": profile["drawEnabled"],
        "buttons": visible_buttons_for(task_id),
        "shapeTypes": {btn: shape_type_for(task_id, btn) for btn in _shape_tool_ids()},
        "editable": editable_shape_types(task_id),
    }


__all__ = [
    "DEFAULT_BUTTON_TASK",
    "MODE_ALIASES",
    "button_of",
    "default_mode_for",
    "default_task_id",
    "describe",
    "editable_shape_types",
    "modes_for",
    "profile_for",
    "shape_type_for",
    "task_for_button",
    "task_ids",
    "visible_buttons_for",
]
