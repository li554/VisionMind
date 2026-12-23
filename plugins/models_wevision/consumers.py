# SPDX-License-Identifier: MIT
"""WeViSion 贡献给标注界面的消费点。

三个消费点都只是 plugins.models_wevision.service 的薄壳：

* wevision.count   计数（框计数 / 点计数）
* wevision.ocr     文字识别（可带文本定位）
* wevision.matting 抠图（alpha）

执行体统一返回 {"ok": bool, "message": str, "result": dict}，
异常一律不往外抛——消费点跑失败只应该让界面提示，不该炸掉标注流程。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from plugins.models_wevision.service import (
    DEFAULT_MODEL_ID,
    WeVisOneUnavailable,
    get_wevisone_service,
)

OWNER = "models_wevision"

#: 标注插件声明的扩展点 id——公开契约，贡献方只需知道字符串，
#: 不必 import 对方模块（对方被禁用时也照常工作，宿主会先暂存条目）。
ANNOTATION_CONSUMERS = "annotation.consumers"

ANNOTATION_HOOKS = "annotation.hooks"

#: (consumer_id, label, order, description, 任务解析器名)
_CONSUMERS = (
    ("wevision.count", "WeViSion：计数", 60, "对当前图片计数（有框用框、有点用点）", "count"),
    ("wevision.ocr", "WeViSion：文字识别", 61, "识别当前图片里的文本（可带文本位置）", "ocr"),
    ("wevision.matting", "WeViSion：抠图", 62, "输出当前图片的 alpha 抠图结果", "matting"),
)


def _payload_image(payload: Dict[str, Any]) -> Any:
    """从标注 payload 里尽可能取到图片（路径或 ndarray）。"""
    image = payload.get("image")
    if image is not None:
        return image
    image = payload.get("image_path")
    if image:
        return image
    service = payload.get("service")
    manual = getattr(service, "manual", None)
    for attr in ("current_image_path", "image_path"):
        value = getattr(manual, attr, None)
        if value:
            return value
    return None


def _text_of(payload: Dict[str, Any]) -> Optional[str]:
    text = payload.get("text") or payload.get("query") or ""
    text = str(text).strip()
    return text or None


def _task_for(kind: str, payload: Dict[str, Any]) -> str:
    if kind == "count":
        return "count_point" if payload.get("points") else "count_box"
    if kind == "ocr":
        return "ocr_grounding" if _text_of(payload) else "ocr"
    return "matting"


def _run_consumer(kind: str, payload: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """消费点执行体：service.run -> {"ok", "message", "result"}。"""
    payload = dict(payload or {})
    task_id = _task_for(kind, payload)
    model_id = payload.get("model_id") or DEFAULT_MODEL_ID
    image = _payload_image(payload)
    if image is None:
        return {
            "ok": False,
            "message": "当前没有可用的图片（payload 缺 image/image_path）",
            "task": task_id,
        }
    try:
        result = get_wevisone_service().run(
            model_id=model_id,
            task=task_id,
            image=image,
            query=_text_of(payload),
            boxes=payload.get("boxes"),
            points=payload.get("points"),
        )
    except WeVisOneUnavailable as exc:
        return {"ok": False, "message": str(exc), "task": task_id, "reason": "unavailable"}
    except ValueError as exc:
        return {"ok": False, "message": str(exc), "task": task_id, "reason": "invalid"}
    except Exception as exc:  # noqa: BLE001 - 消费点绝不向外抛
        return {
            "ok": False,
            "message": "WeViSion 消费点执行失败: %r" % (exc,),
            "task": task_id,
            "reason": "error",
        }
    return {
        "ok": True,
        "message": _message_for(task_id, result),
        "task": task_id,
        "result": result,
    }


def _message_for(task_id: str, result: Dict[str, Any]) -> str:
    if task_id in ("count_box", "count_point"):
        return "计数完成：%d" % int(result.get("count") or 0)
    if task_id in ("ocr", "ocr_grounding"):
        return "识别到 %d 段文本" % len(result.get("texts") or [])
    if task_id == "matting":
        return "抠图完成" if result.get("status") == "ok" else "未产生抠图结果"
    return "完成（%s）" % result.get("status", "ok")


def _count_consumer(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run_consumer("count", payload)


def _ocr_consumer(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run_consumer("ocr", payload)


def _matting_consumer(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return _run_consumer("matting", payload)


_EXECUTORS = {
    "wevision.count": _count_consumer,
    "wevision.ocr": _ocr_consumer,
    "wevision.matting": _matting_consumer,
}


def _required_capability(consumer_id: str, capabilities: List[str]) -> str:
    """消费点所需能力 id（count/ocr/matting 已登记进 MODEL_CAPABILITIES）。

    历史实现只在模型「已声明」该能力时才填 required_capability，因为框架白名单
    里没有这三个名字；现在白名单已收录，直接声明即可 —— availability() 会按模型
    实际能力判断，模型没声明时消费点正确地置灰并给出原因。
    """
    return {
        "wevision.count": "count",
        "wevision.ocr": "ocr",
        "wevision.matting": "matting",
    }.get(consumer_id, "")


def _declared_capabilities(model_id: str) -> List[str]:
    try:
        from core import model_api

        return list(model_api.capabilities_of(model_id) or [])
    except Exception:  # noqa: BLE001
        return []


def register_wevision_consumers(ctx, model_id: str = DEFAULT_MODEL_ID) -> Dict[str, Any]:
    """注册三个消费点，返回 {"registered": [...], "skipped": [...], "failed": [...]}。

    幂等策略：先查扩展点里是否已有同 id 的条目。
    * 已存在（无论 owner 是谁）-> 跳过，不重复贡献，也不抢占他人的条目；
    * 不存在 -> 用 ctx.contribute 贡献（owner 由 PluginContext 记成当前插件）。

    因此 on_load 被重复调用、或插件重载后旧贡献仍残留时，都不会出现重复项。
    """
    from core.extension_points import extension_points as _points

    capabilities = _declared_capabilities(model_id)
    report: Dict[str, Any] = {"registered": [], "skipped": [], "failed": []}
    for consumer_id, label, order, description, _kind in _CONSUMERS:
        existing = _points.item(ANNOTATION_CONSUMERS, consumer_id)
        if existing is not None:
            report["skipped"].append(consumer_id)
            continue
        capability = _required_capability(consumer_id, capabilities)
        try:
            ok = ctx.contribute(
                ANNOTATION_CONSUMERS,
                consumer_id,
                {
                    "label": label,
                    "executor": _EXECUTORS[consumer_id],
                    "scope": "both",
                    "required_capability": capability,
                    "description": description,
                    "task_types": None,
                },
                order=order,
            )
        except Exception as exc:  # noqa: BLE001 - on_load 不能抛
            print("[WeViSion] 注册消费点 %s 失败: %r" % (consumer_id, exc))
            report["failed"].append(consumer_id)
            continue
        (report["registered"] if ok else report["failed"]).append(consumer_id)
    return report


# 回收：本插件贡献的条目由 PluginContext 记在生命周期账本上，宿主卸载/热重载
# 时按下标逆序自动撤回；这里不再提供手工回收函数，避免两套收尾逻辑并存。
