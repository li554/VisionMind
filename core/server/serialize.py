# SPDX-License-Identifier: MIT
"""把模型 wrapper 的返回值序列化成 /v1/run 的响应字段。

服务端不再自带模型实现：它直接调用插件清单里声明的 wrapper（与客户端同一套
`ModelInterface.predict`），因此这里只需要把 `predict()` 返回的 `ModelOutput`
压平成 JSON 字段（`kind == "annotations"` 时）：

* boxes   -> [x1, y1, x2, y2]（原图像素）
* masks   -> 灰度 PNG 的 base64（客户端 RemoteModel._decode_mask 支持）
* polygons-> [[x, y], ...] 的列表
* points  -> [[x, y], ...]
* texts   -> 文本片段（如 WeVisOne 的 response）

其它 kind 的结果原样放进 `results` 字段，由调用方按 kind 解释。
"""

from __future__ import annotations

import base64
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from core.common.model_output import ModelOutput

#: 兼容旧语义的字段别名（payload 里若用这些键名也会被识别）
BOX_KEYS = ("boxes", "bboxes")
MASK_KEYS = ("masks", "alpha")
POLYGON_KEYS = ("polygons", "contours")
POINT_KEYS = ("points", "keypoints")
TEXT_KEYS = ("texts", "text", "response", "caption")


def to_numpy(value: Any) -> Optional[np.ndarray]:
    """torch.Tensor / ndarray / list -> ndarray；None 原样返回 None。"""
    if value is None:
        return None
    if hasattr(value, "detach"):
        return value.detach().cpu().numpy()
    try:
        return np.asarray(value)
    except Exception:  # noqa: BLE001
        return None


def as_list(value: Any) -> List[Any]:
    """把任意张量/数组转成 Python list（失败返回空列表）。"""
    arr = to_numpy(value)
    if arr is None:
        try:
            return list(value)
        except Exception:  # noqa: BLE001
            return []
    try:
        return arr.tolist()
    except Exception:  # noqa: BLE001
        return []


def mask_to_png(mask: Any) -> str:
    """单通道 mask -> 灰度 PNG 的 base64（空 mask 返回空串）。"""
    arr = to_numpy(mask)
    if arr is None:
        return ""
    while arr.ndim > 2:
        arr = arr[0]
    arr = (arr > 0).astype(np.uint8) * 255
    ok, buf = cv2.imencode(".png", arr)
    if not ok:
        return ""
    return base64.b64encode(buf.tobytes()).decode("ascii")


def mask_bbox(mask: Any) -> Optional[List[float]]:
    """mask -> [x1, y1, x2, y2]；空 mask 返回 None。"""
    arr = to_numpy(mask)
    if arr is None:
        return None
    while arr.ndim > 2:
        arr = arr[0]
    binary = (arr > 0).astype(np.uint8)
    x, y, w, h = cv2.boundingRect(binary)
    if w <= 0 or h <= 0:
        return None
    return [float(x), float(y), float(x + w), float(y + h)]


def _payload_of(result: Any) -> Dict[str, Any]:
    """取结果的 payload；只认 `ModelOutput.payload`（自定义容器若带 dict payload 也兼容）。"""
    payload = getattr(result, "payload", None)
    if isinstance(payload, dict):
        return payload
    return {}


def _kind_of(result: Any) -> str:
    kind = getattr(result, "kind", None)
    return kind if isinstance(kind, str) and kind else "unknown"


def _iter_masks(value: Any) -> List[np.ndarray]:
    """masks 可能是 (N,H,W) 数组、`masks.data` 或 list。"""
    data = getattr(value, "data", value)
    arr = to_numpy(data)
    if arr is None:
        try:
            return [to_numpy(item) for item in value if to_numpy(item) is not None]
        except Exception:  # noqa: BLE001
            return []
    if arr.ndim <= 2:
        return [arr]
    return [arr[i] for i in range(arr.shape[0])]


def results_to_payload(results: Any) -> Dict[str, Any]:
    """把 `predict()` 的返回值压平成响应字段。

    只有 `kind == "annotations"` 的结果进 boxes/masks/polygons 等通用字段；
    其它 kind（points/texts/kv/...）按 `{kind, payload, model_id, task}` 原样放进
    `results`，调用方按 kind 自行解释——新增数据类型无需改这里。
    """
    payload: Dict[str, Any] = {
        "boxes": [], "scores": [], "classes": [], "points": [],
        "masks": [], "polygons": [], "texts": [], "results": [],
    }
    if results is None:
        return payload
    if not isinstance(results, (list, tuple)):
        results = [results]

    for result in results:
        kind = _kind_of(result)
        data = _payload_of(result)
        if kind != "annotations":
            if isinstance(result, ModelOutput):
                payload["results"].append(result.as_dict())
            else:
                payload["results"].append({"kind": kind, "payload": data})
            continue

        boxes = data.get("boxes")
        conf = data.get("scores")
        cls = data.get("classes")
        if boxes is not None:
            for index, box in enumerate(as_list(boxes)):
                if not isinstance(box, (list, tuple)) or len(box) < 4:
                    continue
                payload["boxes"].append([float(v) for v in box[:4]])
                if conf is not None:
                    scores = as_list(conf)
                    payload["scores"].append(
                        float(scores[index]) if index < len(scores) else 0.0)
                if cls is not None:
                    classes = as_list(cls)
                    payload["classes"].append(
                        int(classes[index]) if index < len(classes) else 0)

        masks = data.get("masks")
        if masks is not None:
            encoded: List[str] = []
            for mask in _iter_masks(masks):
                png = mask_to_png(mask)
                if png:
                    encoded.append(png)
            payload["masks"].extend(encoded)
            #: 只有掩码没有框时（如 WeVisOne 的 segmentation），用外接框补齐
            if not payload["boxes"]:
                for mask in _iter_masks(masks):
                    box = mask_bbox(mask)
                    if box:
                        payload["boxes"].append(box)
                        payload["scores"].append(1.0)
                        payload["classes"].append(0)

        polygons = data.get("polygons")
        if polygons is not None:
            polygon_list = as_list(polygons)
            if polygon_list and isinstance(polygon_list[0], (int, float)):
                #: 单条扁平坐标 [x1, y1, x2, y2, ...]（cv2 轮廓常见形态）
                coords = [float(v) for v in polygon_list]
                payload["polygons"].append(
                    [[coords[i], coords[i + 1]]
                     for i in range(0, len(coords) - 1, 2)])
            else:
                for polygon in polygon_list:
                    if not isinstance(polygon, (list, tuple)) or not polygon:
                        continue
                    if isinstance(polygon[0], (int, float)):
                        coords = [float(v) for v in polygon]
                        payload["polygons"].append(
                            [[coords[i], coords[i + 1]]
                             for i in range(0, len(coords) - 1, 2)])
                        continue
                    payload["polygons"].append(
                        [[float(p[0]), float(p[1])] for p in polygon
                         if isinstance(p, (list, tuple)) and len(p) >= 2])

        points = data.get("points")
        if points is not None:
            for point in as_list(points):
                if isinstance(point, (list, tuple)) and len(point) >= 2:
                    payload["points"].append([float(point[0]), float(point[1])])

        texts = data.get("texts") or data.get("text") or data.get("response")
        if isinstance(texts, str):
            if texts.strip():
                payload["texts"].append(texts)
        elif texts:
            payload["texts"].extend(str(t) for t in as_list(texts) if str(t))

    if payload["boxes"]:
        payload["count"] = len(payload["boxes"])
    elif payload["points"]:
        payload["count"] = len(payload["points"])
    return payload
