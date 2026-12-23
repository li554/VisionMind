# SPDX-License-Identifier: MIT
"""任务声明驱动的模型输出归一化（核心默认实现）。

模型只负责产出 `ModelOutput`；把 payload 转成 annotation dict 的规则由
`TaskType.result_kind` / `TaskType.normalizer_ref` 声明：

- 未声明 normalizer 且 `result_kind == "annotations"`：用本模块的默认实现
  （payload 里 boxes/scores/classes/masks/polygons/names → [{label,bbox,polygons,conf}]）；
- 其它 `result_kind` 必须声明 normalizer（"@module.py:func"），否则该结果被忽略并打日志。

新增数据类型只需要在插件清单里写 `resultKind` + `normalizer`，批量/引擎/归一化都不用改。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from core.common.task_registry import task_registry


def _as_numpy(value):
    if value is None:
        return None
    if hasattr(value, "detach"):
        return value.detach().cpu().numpy()
    return np.asarray(value)


def shape_mode_for_task(task_id: Optional[str]) -> str:
    """任务 -> 形状转换模式（obb / det / 空），由任务声明的形状类型推导。"""
    if not task_id:
        return ""
    task = task_registry.get(task_registry.canonical(task_id))
    kinds = set(getattr(task, "shape_kinds", []) or [])
    if "rotation" in kinds:
        return "obb"
    if "rectangle" in kinds and not ({"polygon", "mask"} & kinds):
        return "det"
    return ""


def normalize_annotation(ann: Dict[str, Any], default_label: str = "object") -> Dict[str, Any]:
    """归一化单个标注，确保包含 bbox 与 label 字段。"""
    result = dict(ann)
    pts = result.get("points")
    if pts and "bbox" not in result:
        if result.get("type") == "rect" and len(pts) >= 2:
            p1, p2 = pts[0], pts[1]
            x1, y1 = p1
            x2, y2 = p2
            result["bbox"] = [int(min(x1, x2)), int(min(y1, y2)),
                              int(abs(x2 - x1)), int(abs(y2 - y1))]
        else:
            flat_pts = []
            for p in pts:
                if hasattr(p, "__len__") and len(p) >= 2:
                    flat_pts.append([float(p[0]), float(p[1])])
            if flat_pts:
                result["polygons"] = [flat_pts]
                xs = [p[0] for p in flat_pts]
                ys = [p[1] for p in flat_pts]
                result["bbox"] = [float(min(xs)), float(min(ys)),
                                  float(max(xs) - min(xs)), float(max(ys) - min(ys))]
    if "label" not in result:
        result["label"] = default_label or "object"
    return result


def convert_annotation_mode(ann: Dict[str, Any], target_mode: str) -> Dict[str, Any]:
    """把标注转换成指定形状模式（obb / det）。"""
    result = dict(ann)
    if target_mode == "obb":
        if result.get("polygons"):
            all_pts = []
            for p in result["polygons"]:
                all_pts.extend(p)
            if all_pts:
                pts = np.array(all_pts, dtype=np.float32)
                if len(pts) > 4:
                    rect = cv2.minAreaRect(pts)
                    box = cv2.boxPoints(rect).tolist()
                    result["polygons"] = [box]
        elif result.get("bbox"):
            x, y, w, h = result["bbox"]
            result["polygons"] = [[(float(x), float(y)), (float(x + w), float(y)),
                                   (float(x + w), float(y + h)), (float(x), float(y + h))]]
        if result.get("polygons"):
            all_pts = []
            for p in result["polygons"]:
                all_pts.extend(p)
            if all_pts:
                xs = [pt[0] for pt in all_pts]
                ys = [pt[1] for pt in all_pts]
                result["bbox"] = [float(min(xs)), float(min(ys)),
                                  float(max(xs) - min(xs)), float(max(ys) - min(ys))]
        result["shape_type"] = "rotation"
    elif target_mode == "det":
        if result.get("bbox"):
            result["shape_type"] = "rectangle"
        elif result.get("polygons"):
            pts = result["polygons"][0]
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            result["bbox"] = [float(min(xs)), float(min(ys)),
                              float(max(xs) - min(xs)), float(max(ys) - min(ys))]
            result["shape_type"] = "rectangle"
    return result


def normalize_annotations(annotations: List[Dict[str, Any]], task_mode: Optional[str],
                          default_label: str = "object") -> None:
    """就地把标注列表归一化，并按任务形状类型转换。"""
    shape_mode = shape_mode_for_task(task_mode)
    for ann in annotations:
        normalized = normalize_annotation(ann, default_label)
        if shape_mode:
            normalized = convert_annotation_mode(normalized, shape_mode)
        ann.clear()
        ann.update(normalized)


def _polygon_points(value):
    """把 payload 里的一条多边形（可能是 [[x,y],...] 或嵌套一层）转成 ndarray。"""
    if value is None:
        return None
    arr = _as_numpy(value)
    if arr is None:
        return None
    arr = np.asarray(arr, dtype=np.float32)
    if arr.ndim == 3 and arr.shape[0] == 1:
        arr = arr[0]
    if arr.ndim != 2 or arr.shape[1] < 2 or len(arr) < 3:
        return None
    return arr[:, :2]


def payload_to_annotations(payload: Dict[str, Any], default_label: str = "object",
                           texts: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """annotations 类 payload → annotation dict 列表（bbox 为 x,y,w,h）。"""
    payload = payload or {}
    boxes = _as_numpy(payload.get("boxes"))
    scores = _as_numpy(payload.get("scores"))
    classes = _as_numpy(payload.get("classes"))
    names = payload.get("names") or {}
    polygons = payload.get("polygons")

    count = 0
    if polygons is not None:
        count = len(polygons)
    elif boxes is not None:
        count = len(boxes)

    annotations: List[Dict[str, Any]] = []
    for i in range(count):
        ann: Dict[str, Any] = {
            "conf": float(scores[i]) if scores is not None and i < len(scores) else 1.0,
        }
        points = None
        if polygons is not None and i < len(polygons) and polygons[i]:
            raw = polygons[i]
            points = _polygon_points(raw)
            if points is None and isinstance(raw, (list, tuple)) and raw:
                points = _polygon_points(raw[0])
        if points is not None:
            ann["polygons"] = [points]
            x, y, w, h = cv2.boundingRect(points.astype(np.int32))
            ann["bbox"] = [int(x), int(y), int(w), int(h)]
        elif boxes is not None and i < len(boxes):
            b = [float(v) for v in list(boxes[i])[:4]]
            ann["bbox"] = [int(round(b[0])), int(round(b[1])),
                           int(round(b[2] - b[0])), int(round(b[3] - b[1]))]
        else:
            continue

        label = default_label
        if classes is not None and i < len(classes):
            class_id = int(classes[i])
            if texts and 0 <= class_id < len(texts):
                label = str(texts[class_id])
            elif isinstance(names, dict) and class_id in names:
                label = str(names[class_id])
            elif isinstance(names, (list, tuple)) and 0 <= class_id < len(names):
                label = str(names[class_id])
        elif texts and len(texts) == 1:
            label = str(texts[0])
        ann["label"] = label or "object"
        annotations.append(ann)
    return annotations


def normalize_output(output, task_id: Optional[str] = None,
                    default_label: str = "object",
                    texts: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    """把单个 `ModelOutput` 归一化成 annotation dict 列表。

    任务声明了 normalizer 就交给它；否则只有 `annotations` 类结果能被默认实现处理。
    """
    if output is None:
        return []
    task = task_registry.get(task_registry.canonical(task_id)) if task_id else None
    if task is not None:
        custom = task_registry.normalizer_for(task.id)
        if custom is not None:
            return list(custom(output) or [])
    kind = getattr(output, "kind", "annotations")
    if kind != "annotations":
        print("[AnnotationResult] 结果类型 %r 没有声明 normalizer（任务 %s），已忽略"
              % (kind, task_id or "-"))
        return []
    annotations = payload_to_annotations(getattr(output, "payload", None) or {},
                                         default_label, texts)
    normalize_annotations(annotations, task_id, default_label)
    return annotations
