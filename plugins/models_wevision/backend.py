# SPDX-License-Identifier: MIT
"""WeVisOne-VL 真实推理后端（服务端 / 客户端共用同一份实现）。

这个后端只做三件事：

1. 把框架给的输入（ndarray / 路径、参考框、文本提示）翻译成 WeVisOne-VL
   的调用签名；
2. 把 WeVisOne-VL 的输出（response 文本 + 归一化框 + 概率图）翻译成框架的
   统一结果（boxes / scores / labels / points / masks / polygons / texts）；
3. 缺库、缺权重时抛 BackendNotAvailable，让上层报「不可用」而不是崩掉。

它不依赖 core.server，也不依赖 Qt —— 服务端和客户端都能导入。
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List

import numpy as np

from core.common.model_output import ModelOutput

#: 框架任务 id -> WeVisOne 任务名
TASK_MAP: Dict[str, str] = {
    "detect": "detection",
    "detection": "detection",
    "obb": "detection",
    "refer": "referring",
    "referring": "referring",
    "point": "point",
    "count_box": "count_box",
    "count_point": "count_point",
    "segment": "segmentation",
    "segmentation": "segmentation",
    "matting": "matting",
    "ocr": "ocr",
    "ocr_grounding": "ocr_grounding",
    "freeform": "freeform",
}

#: 支持的任务（框架任务 id）
SUPPORTED = frozenset(TASK_MAP)

#: 需要文本提示的任务
_QUERY_REQUIRED = frozenset({"referring", "ocr_grounding", "freeform"})

#: response 里的坐标 token：<0> .. <1000>
_COORD_RE = re.compile(r"<(\d{1,4})>")

#: response 里的框段：<box><0><12>...</box>
_BOX_RE = re.compile(r"<box>(.*?)</box>", re.S)


class BackendNotAvailable(RuntimeError):
    """权重目录缺失 / 推理库未安装。"""


def _weight_dir_ok(path: str) -> bool:
    """目录里要有主权重与 config.json（WeVisOne-VL 的硬要求）。"""
    if not path or not os.path.isdir(path):
        return False
    names = set(os.listdir(path))
    has_main = any(n.endswith((".safetensors", ".bin", ".pt")) for n in names)
    return has_main and "config.json" in names


def resolve_model_dir(candidates: Any) -> str:
    """在候选路径里找第一个像「完整权重目录」的。"""
    for item in candidates or []:
        for piece in str(item).split(","):
            piece = piece.strip()
            if not piece:
                continue
            if _weight_dir_ok(piece):
                return piece
            parent = os.path.dirname(piece)
            if parent and _weight_dir_ok(parent):
                return parent
    return ""


def _to_pil(image: Any):
    from PIL import Image

    if isinstance(image, (str, os.PathLike)):
        return Image.open(str(image)).convert("RGB")
    if isinstance(image, Image.Image):
        return image.convert("RGB")
    arr = np.asarray(image)
    if arr.ndim == 2:
        arr = np.stack([arr] * 3, axis=-1)
    if arr.shape[-1] == 4:
        arr = arr[:, :, :3]
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    return Image.fromarray(arr[:, :, ::-1]).convert("RGB")  # BGR -> RGB


def _query_text(query: Any) -> str:
    if query is None:
        return ""
    if isinstance(query, (list, tuple)):
        return ", ".join(str(q).strip() for q in query if str(q).strip())
    return str(query).strip()


def _parse_points(text: str, width: int, height: int) -> List[List[float]]:
    """把 response 里的坐标 token 两两成对还原成像素点。"""
    nums = [int(m) for m in _COORD_RE.findall(text or "")]
    out: List[List[float]] = []
    for i in range(0, len(nums) - 1, 2):
        out.append([nums[i] / 1000.0 * width, nums[i + 1] / 1000.0 * height])
    return out


def _parse_boxes(text: str, width: int, height: int) -> List[List[float]]:
    """从 <box> 段里解析框；坐标是 0..1000 的 token。"""
    out: List[List[float]] = []
    for chunk in _BOX_RE.findall(text or ""):
        nums = [int(m) for m in _COORD_RE.findall(chunk)]
        for i in range(0, len(nums) - 3, 4):
            x1 = nums[i] / 1000.0 * width
            y1 = nums[i + 1] / 1000.0 * height
            x2 = nums[i + 2] / 1000.0 * width
            y2 = nums[i + 3] / 1000.0 * height
            if x1 > x2:
                x1, x2 = x2, x1
            if y1 > y2:
                y1, y2 = y2, y1
            if x2 - x1 < 1 or y2 - y1 < 1:
                continue
            out.append([float(x1), float(y1), float(x2), float(y2)])
    return out


def _polygons_of(mask: np.ndarray) -> List[List[float]]:
    """二值图 -> 轮廓多边形（外轮廓，取点简化）。"""
    try:
        import cv2
    except Exception:  # noqa: BLE001 - 没有 cv2 就不给多边形
        return []
    data = np.asarray(mask)
    arr = (data > 0.5).astype(np.uint8) if data.max() > 1 else (data > 0).astype(np.uint8)
    contours, _ = cv2.findContours(arr, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours and data.max() > 0:
        wide = (data > (0.1 * data.max())).astype(np.uint8)
        contours, _ = cv2.findContours(wide, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    out: List[List[float]] = []
    for contour in contours:
        if contour is None or len(contour) < 3:
            continue
        approx = cv2.approxPolyDP(contour, 2.0, True).reshape(-1, 2)
        if len(approx) < 3:
            continue
        out.append([float(v) for pair in approx for v in pair])
    return out


class WeVisOneInferenceBackend:
    """service 期望的后端对象：实现 infer(task, image, query, boxes, points)。"""

    def __init__(self, model_dir: str, device: str = "auto", dtype: str = "bfloat16"):
        self.model_dir = model_dir
        self.device = device or "auto"
        self.dtype = dtype or "bfloat16"
        self._model = None
        self._lock = None

    def _ensure(self):
        if self._model is not None:
            return self._model
        if not _weight_dir_ok(self.model_dir):
            raise BackendNotAvailable(
                "权重目录不完整（缺模型文件或 config.json）：%s" % self.model_dir
            )
        try:
            from wevisone_vl import WeVisOneVL  # type: ignore
        except Exception as exc:  # noqa: BLE001
            raise BackendNotAvailable(
                "未安装 WeVisOne-VL 推理包（git clone 后 pip install -e .）：%s" % exc
            )
        import threading

        self._lock = threading.RLock()
        print("[WeVisOne] 加载模型：%s（device=%s）" % (self.model_dir, self.device), flush=True)
        self._model = WeVisOneVL(
            self.model_dir,
            backend="transformers",
            device=self.device,
            dtype=self.dtype,
        )
        print("[WeVisOne] 模型就绪", flush=True)
        return self._model

    def close(self):
        self._model = None

    def infer(self, task: str = "detection", image: Any = None, query: Any = None,
              boxes: Any = None, points: Any = None) -> Dict[str, Any]:
        task_key = str(task or "").strip().lower()
        wevis_task = TASK_MAP.get(task_key, task_key or "detection")
        text = _query_text(query)
        if wevis_task in _QUERY_REQUIRED and not text:
            raise ValueError("任务 %s 需要文本提示（query）" % task_key)

        model = self._ensure()
        pil = _to_pil(image)
        width, height = pil.size
        kwargs: Dict[str, Any] = {}
        if boxes:
            kwargs["reference_boxes"] = np.asarray(boxes, dtype=np.float32).reshape(-1, 4)

        with self._lock:
            result = model.predict(pil, task=wevis_task, query=text, **kwargs)

        response = getattr(result, "response", "") or ""
        raw_boxes = list(getattr(result, "boxes", None) or [])
        raw_masks = list(getattr(result, "masks", None) or [])

        out_boxes: List[List[float]] = []
        for item in raw_boxes:
            try:
                x1, y1, x2, y2 = [float(v) for v in list(item)[:4]]
            except Exception:  # noqa: BLE001
                continue
            if max(x1, y1, x2, y2) <= 1.5:  # 归一化坐标
                x1, x2 = x1 * width, x2 * width
                y1, y2 = y1 * height, y2 * height
            if x1 > x2:
                x1, x2 = x2, x1
            if y1 > y2:
                y1, y2 = y2, y1
            out_boxes.append([x1, y1, x2, y2])
        if not out_boxes and response:
            out_boxes = _parse_boxes(response, width, height)

        masks: List[np.ndarray] = []
        polygons: List[List[float]] = []
        for item in raw_masks:
            arr = np.asarray(item)
            if arr.ndim != 2:
                continue
            peak = float(arr.max()) if arr.size else 0.0
            if wevis_task == "matting":
                mask = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
            elif arr.dtype == np.uint8 and peak > 1:
                mask = (arr > 127).astype(np.uint8)
            elif peak > 0:
                # 概率图峰值可能远低于 0.5（小目标/软边），按峰值自适应取阈值
                mask = (arr > max(0.5 * peak, 0.05)).astype(np.uint8)
            else:
                mask = np.zeros(arr.shape, dtype=np.uint8)
            masks.append(mask)
            if wevis_task != "matting":
                polygons.extend(_polygons_of(mask))

        pts: List[List[float]] = []
        if wevis_task in ("point", "count_point"):
            pts = _parse_points(response, width, height)

        count = len(pts) if wevis_task == "count_point" else len(out_boxes)
        return {
            "boxes": out_boxes,
            "scores": [1.0] * len(out_boxes),
            "labels": [text or ""] * len(out_boxes),
            "points": pts,
            "masks": masks,
            "polygons": polygons,
            "texts": [response] if response else [],
            "count": count,
        }


def to_result_object(payload) -> ModelOutput:
    """把 service.run() 的统一 dict 转成框架的结果对象。"""
    payload = payload or {}
    boxes = list(payload.get("boxes") or [])
    scores = list(payload.get("scores") or [])
    labels = list(payload.get("labels") or [])
    classes = [i for i, _ in enumerate(boxes)]
    mask_list = [m for m in (payload.get("masks") or []) if isinstance(m, np.ndarray)]
    if mask_list and len({m.shape for m in mask_list}) == 1:
        mask_data = np.stack(mask_list)
    elif mask_list:
        mask_data = mask_list
    else:
        mask_data = None
    if not scores:
        scores = [1.0] * len(boxes)
    if not labels:
        labels = [""] * len(boxes)
    return ModelOutput(
        kind="annotations",
        payload={
            "boxes": np.asarray(boxes, dtype=np.float32).reshape(-1, 4),
            "scores": np.asarray(scores, dtype=np.float32).reshape(-1),
            "classes": np.asarray(classes, dtype=np.float32).reshape(-1),
            "masks": mask_data,
            "names": {i: str(name) for i, name in enumerate(labels)},
            "polygons": list(payload.get("polygons")
                             or (payload.get("raw") or {}).get("polygons")
                             or []),
            "points": list(payload.get("points") or []),
            "texts": list(payload.get("texts") or []),
            "count": payload.get("count"),
            "orig_img": None,
        },
        model_id="wevision",
        task=str(payload.get("task") or ""),
    )
