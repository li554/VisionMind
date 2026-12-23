# SPDX-License-Identifier: MIT
"""绘制工具的"任务视图"：把任务类型（含插件任务）映射为可用的绘制工具。

为什么需要这一层
----------------
任务类型以前是硬编码的 det/seg/obb，工具栏按钮与任务模式各自写死；
插件任务（contributes.taskTypes）声明了自己的 shape_kinds，界面需要据此
收窄/放开绘制工具，而不是继续硬编码三件套。

约定
----
- shape kind 是数据概念：rectangle / polygon / mask / rotation；
- button id 是界面概念：rect / poly / obb（编辑、ROI 等非绘制工具不在此列）；
- 未知任务或注册表中查不到时，放开全部绘制工具（宁可多给，不可误禁）。

与 `annotation.tools` 扩展点的关系
--------------------------------
本模块是内核侧的「独立默认表」：不依赖插件、可为无插件场景和测试提供
buttons_for / describe 等纯函数。标注界面实际显示哪些工具、每个工具对应
什么绘制模式，以标注插件声明的 `annotation.tools` 扩展点为准（见
plugins/annotation/tools.py）。两者冲突时以扩展点为准。
"""
from typing import Dict, List, Optional

#: shape kind -> 界面按钮/文案
SHAPE_KINDS: Dict[str, dict] = {
    "rectangle": {"button": "rect", "label": "矩形", "tooltip": "矩形标注 (R/3)"},
    "polygon": {"button": "poly", "label": "多边形", "tooltip": "多边形标注 (P/4)"},
    "mask": {"button": "poly", "label": "掩膜", "tooltip": "多边形标注 (P/4)"},
    "rotation": {"button": "obb", "label": "旋转框", "tooltip": "旋转检测 (X/5)"},
    # 关键点：一个 shape 只承载一个点，保存为 labelme 的 shape_type="point"
    "point": {"button": "point", "label": "关键点", "tooltip": "关键点标注 (K/8)"},
}

#: 界面顺序固定的绘制按钮
DRAWING_BUTTONS = ("rect", "poly", "obb", "point")

#: 按钮 -> 该按钮产生的 shape_type
BUTTON_SHAPE_TYPES = {"rect": ("rectangle", "rect"), "poly": ("polygon", "mask"),
                      "obb": ("rotation",), "point": ("point",)}

#: 未知任务时的兜底：全部放开
DEFAULT_SHAPE_KINDS = ("rectangle", "polygon", "mask", "rotation", "point")


def _task(task_id: Optional[str]):
    """按 id 取任务定义（兼容 "detection" 等别名）；未注册的 id 返回 None。

    别名表只有一份，在 core.common.task_registry.TASK_ALIASES；这里调用
    canonical 而不是 normalize —— 后者会把未知 id 回落成默认任务，那样
"未知任务放开全部工具"就永远不会发生。
    """
    try:
        from core.common.task_registry import task_registry
        tid = task_registry.canonical(task_id)
        return task_registry.get(tid) if tid else None
    except Exception:  # noqa: BLE001
        return None


def shape_kinds_for(task_id: Optional[str]) -> List[str]:
    """任务声明的 shape kinds（未知任务返回全部）。"""
    task = _task(task_id)
    if task is not None and task.shape_kinds:
        return list(task.shape_kinds)
    return list(DEFAULT_SHAPE_KINDS)


def buttons_for(task_id: Optional[str]) -> List[str]:
    """该任务可用的绘制按钮 id 列表（按界面顺序）。"""
    kinds = set(shape_kinds_for(task_id))
    return [btn for btn in DRAWING_BUTTONS
            if any(SHAPE_KINDS[k]["button"] == btn for k in kinds if k in SHAPE_KINDS)]


def visible_buttons(task_id: Optional[str]) -> Dict[str, bool]:
    """三个绘制按钮的可用状态；缺失的 key 视为可用。"""
    allowed = set(buttons_for(task_id))
    return {btn: (btn in allowed) for btn in DRAWING_BUTTONS}


def tools_for_task(task_id: Optional[str]) -> List[dict]:
    """任务对应的绘制工具描述（id/label/tooltip/shape_kinds），供动态建工具栏。"""
    kinds = set(shape_kinds_for(task_id))
    tools = []
    for btn in buttons_for(task_id):
        btn_kinds = [k for k, meta in SHAPE_KINDS.items()
                     if meta["button"] == btn and k in kinds]
        meta = SHAPE_KINDS[btn_kinds[0]]
        tools.append({"id": btn, "label": meta["label"],
                      "tooltip": meta["tooltip"], "shape_kinds": btn_kinds})
    return tools


def shape_types_for(task_id: Optional[str]) -> List[str]:
    """该任务可保存的 shape_type 集合（校验/迁移用）。"""
    out: List[str] = []
    for btn in buttons_for(task_id):
        for st in BUTTON_SHAPE_TYPES.get(btn, ()):
            if st not in out:
                out.append(st)
    return out


def requires_rotation(task_id: Optional[str]) -> bool:
    task = _task(task_id)
    return bool(getattr(task, "requires_rotation", False)) if task is not None else False


def describe(task_id: Optional[str]) -> dict:
    """诊断信息：任务 id、shape kinds、可用按钮。"""
    task = _task(task_id)
    return {"task": getattr(task, "id", None), "shape_kinds": shape_kinds_for(task_id),
            "buttons": buttons_for(task_id), "rotation": requires_rotation(task_id)}
