# SPDX-License-Identifier: MIT
"""annotation.drawing_behaviors 扩展点：画布交互族注册。

内置交互族（edit / rect / polygon / sam / obb / roi / ai_rect / point）由画布自己
实现；插件通过本扩展点注册**全新交互**（例如直线、曲线、文本输入）：

- 注册后，`annotation.drawing_modes` 的模式可以把 `behavior` 指向它；
- 画布在鼠标/键盘/绘制的入口优先询问 handler：返回 True 表示这次事件已被接管，
  画布不再执行内置逻辑；
- handler 通过 `widget` 的公开能力完成自己的交互（坐标换算、读取标注、提交标注、
  刷新视图），不需要触碰画布内部字段。

用法：

    from plugins.annotation import behaviors as annotation_behaviors

    class LineBehavior(annotation_behaviors.DrawingBehavior):
        id = "line"

        def on_press(self, widget, event, img_pos):
            if img_pos is None:
                return False
            widget.bo_line_start = (img_pos.x(), img_pos.y())
            widget.update()
            return True

        def on_release(self, widget, event, img_pos):
            start = getattr(widget, "bo_line_start", None)
            widget.bo_line_start = None
            if start is None or img_pos is None:
                return False
            widget.commit_shape({"type": "line", "shape_type": "line",
                                 "points": [list(start), [img_pos.x(), img_pos.y()]]})
            return True

        def on_leave(self, widget):
            widget.bo_line_start = None

    def on_load(ctx):
        point_id = annotation_behaviors.declare(ctx)   # "annotation.drawing_behaviors"
        ctx.contribute(point_id, "line", LineBehavior)
"""
from typing import List, Optional

from core.extension_points import ExtensionContract

BEHAVIOR_POINT = "annotation.drawing_behaviors"

#: handler 可以覆写的事件方法（全部可选，返回 True 表示已消费该事件）
HOOKS = (
    "on_enter",
    "on_leave",
    "on_press",
    "on_move",
    "on_release",
    "on_double_click",
    "on_key",
    "paint",
)

#: 一个 handler 至少要实现这些方法，画布才有可接管的事件
REQUIRED_HOOKS = ("on_press", "on_move", "on_release", "paint")


class DrawingBehavior:
    """新交互族的基类：覆写需要的事件方法即可。

    事件方法签名：

    - ``on_enter(widget)`` / ``on_leave(widget)``：模式进入/离开
    - ``on_press(widget, event, img_pos)`` / ``on_move(...)`` / ``on_release(...)``
    - ``on_double_click(widget, event, img_pos)``
    - ``on_key(widget, event)``
    - ``paint(widget, painter)``

    ``widget`` 是 ``DrawingWidget``；``img_pos`` 是 ``QPointF`` 或 None（点在图像外）。
    """

    id = ""

    def on_enter(self, widget):
        return None

    def on_leave(self, widget):
        return None

    def on_press(self, widget, event, img_pos):
        return False

    def on_move(self, widget, event, img_pos):
        return False

    def on_release(self, widget, event, img_pos):
        return False

    def on_double_click(self, widget, event, img_pos):
        return False

    def on_key(self, widget, event):
        return False

    def paint(self, widget, painter):
        return None


def _pick(payload, name, default=None):
    if isinstance(payload, dict):
        return payload.get(name, default)
    return getattr(payload, name, default)


def _validate_behavior(payload):
    """校验一个交互族条目：类/实例且实现了必需的事件方法。"""
    if payload is None:
        return "交互族不能为空"
    missing = [name for name in REQUIRED_HOOKS
               if not callable(_pick(payload, name, None))]
    if missing:
        return "交互族缺少方法：%s（可选钩子：%s）" % (", ".join(missing), ", ".join(HOOKS))
    return None


def declare(ctx) -> str:
    """声明 annotation.drawing_behaviors 扩展点，返回完整 id。"""
    return ctx.declare_extension_point(
        "drawing_behaviors",
        kind="item",
        title="画布交互族",
        order=3,
        purpose="允许插件注册新的绘制交互（画布事件入口优先交给 handler）。",
        registration=("id", "on_press", "on_move", "on_release", "on_double_click",
                      "on_key", "on_enter", "on_leave", "paint"),
        key_domain="交互族 id（小写标识），由 drawing_modes.behavior 引用",
        replace_risk="同 id 覆盖会让画布切换交互实现，旧模式立即受影响；新增交互优先用新 id",
        contract=ExtensionContract(unique_ids=True, allow_override=True,
                                   validate=_validate_behavior),
    )


def _entries(ctx=None):
    try:
        if ctx is not None:
            return list(ctx.extension_items(BEHAVIOR_POINT))
        from core.extension_points import extension_points
        return list(extension_points.items(BEHAVIOR_POINT))
    except Exception:  # noqa: BLE001
        return []


def behavior_ids(ctx=None) -> List[str]:
    """已注册的交互族 id（不含内置 8 族）。"""
    return [entry.item_id for entry in _entries(ctx)]


def handler(ctx=None, behavior_id: str = ""):
    """取交互族 handler 实例；未注册返回 None。

    实例按条目缓存，保证插件可以在 handler 上保存自己的交互状态。
    """
    key = str(behavior_id or "").strip().lower()
    if not key:
        return None
    for entry in _entries(ctx):
        if entry.item_id != key:
            continue
        payload = entry.payload
        if isinstance(payload, type):
            try:
                return payload()
            except Exception:  # noqa: BLE001
                return None
        return payload
    return None


__all__ = [
    "BEHAVIOR_POINT",
    "DrawingBehavior",
    "HOOKS",
    "REQUIRED_HOOKS",
    "behavior_ids",
    "declare",
    "handler",
]
