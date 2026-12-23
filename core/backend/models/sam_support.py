# SPDX-License-Identifier: MIT
"""Shared helpers for the official SAM 1 / SAM 2 / SAM 3 adapters.

The application internally uses OpenCV BGR images and ``[x, y, w, h]`` boxes.
Meta's official SAM libraries expect RGB images and ``[x1, y1, x2, y2]`` boxes.
Keeping that conversion here makes all three adapters behave consistently.
"""
from __future__ import annotations

import numpy as np
import cv2
import torch

from core.backend.models.base import ModelInterface
from core.common.model_output import ModelOutput


def image_to_rgb(image: np.ndarray) -> np.ndarray:
    """Return a contiguous RGB uint8 image for the official SAM predictors."""
    arr = np.asarray(image)
    if arr.ndim == 2:
        arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2RGB)
    elif arr.ndim == 3 and arr.shape[2] == 4:
        arr = cv2.cvtColor(arr, cv2.COLOR_BGRA2RGB)
    elif arr.ndim == 3 and arr.shape[2] == 3:
        arr = cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)
    else:
        raise ValueError(f"不支持的单帧图像形状: {arr.shape}")
    return np.ascontiguousarray(arr)


def boxes_xyxy(bboxes, image_shape) -> list[np.ndarray]:
    """Convert internal xywh boxes to validated official xyxy boxes."""
    if bboxes is None:
        return []
    arr = np.asarray(bboxes, dtype=np.float32)
    if arr.size == 0:
        return []
    if arr.ndim == 1:
        arr = arr[None, :]
    if arr.ndim != 2 or arr.shape[1] < 4:
        raise ValueError(f"bboxes 需要 N×4 的 [x, y, w, h]，收到 {arr.shape}")
    h, w = image_shape[:2]
    result = []
    for row in arr[:, :4]:
        x, y, bw, bh = (float(v) for v in row)
        if not np.isfinite([x, y, bw, bh]).all() or bw <= 0 or bh <= 0:
            continue
        x1 = float(np.clip(x, 0, w - 1))
        y1 = float(np.clip(y, 0, h - 1))
        x2 = float(np.clip(x + bw, 0, w))
        y2 = float(np.clip(y + bh, 0, h))
        if x2 > x1 and y2 > y1:
            result.append(np.asarray([x1, y1, x2, y2], dtype=np.float32))
    return result


def first_point_group(points, labels, image_shape=None):
    """Return ``(coords N×2, labels N)`` for the first prompt group.

    The application passes points as ``[[[x, y], ...]]`` with matching labels
    ``[[1, 0, ...]]``. A plain ``[[x, y], ...]`` / ``[x, y]`` is accepted too so
    the adapter stays easy to call from scripts.
    """
    if points is None:
        return None, None
    arr = np.asarray(points, dtype=np.float32)
    if arr.size == 0:
        return None, None
    if arr.ndim == 3:
        arr = arr[0]
    elif arr.ndim == 1:
        arr = arr.reshape(1, 2)
    if arr.ndim != 2 or arr.shape[1] != 2:
        raise ValueError(f"points 需要 N×2 坐标（或一组 N×2），收到 {arr.shape}")
    lab = np.ones((len(arr),), dtype=np.int64) if labels is None else np.asarray(labels).reshape(-1)
    lab = lab.astype(np.int64, copy=False)
    if len(lab) != len(arr):
        raise ValueError(f"points 与 labels 数量不一致: {len(arr)} != {len(lab)}")
    if image_shape is not None:
        h, w = image_shape[:2]
        arr = arr.copy()
        arr[:, 0] = np.clip(arr[:, 0], 0, w - 1)
        arr[:, 1] = np.clip(arr[:, 1], 0, h - 1)
    return arr, lab


def _mask_array(value) -> np.ndarray:
    if hasattr(value, "detach"):
        value = value.detach().cpu().numpy()
    arr = np.asarray(value)
    if arr.ndim == 4 and arr.shape[1] == 1:
        arr = arr[:, 0]
    elif arr.ndim == 2:
        arr = arr[None, ...]
    if arr.ndim != 3:
        raise ValueError(f"分割掩码需要 N×H×W，收到 {arr.shape}")
    return arr


def _score_array(value) -> np.ndarray:
    """Scores may be NumPy arrays or framework tensors."""
    if hasattr(value, "detach"):
        value = value.detach().cpu().numpy()
    return np.asarray(value, dtype=np.float32).reshape(-1)


def resize_mask(mask: np.ndarray, shape) -> np.ndarray:
    """Bring a mask back to the original image size (nearest neighbour)."""
    h, w = shape[:2]
    if mask.shape[:2] == (h, w):
        return mask.astype(np.float32, copy=False)
    return cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST).astype(np.float32)


def build_output(model_type: str, image: np.ndarray, masks, scores=None, classes=None,
                 names=None, task: str = "segmentation"):
    """Create the application's ModelOutput from official SAM masks.

    Empty masks are dropped; remaining masks are binary float32 (N, H, W) at the
    original image resolution, sorted nowhere (callers keep their own ordering).
    """
    if masks is None:
        return None
    arr = _mask_array(masks)
    if len(arr) == 0:
        return None
    arr = np.stack([resize_mask(m, image.shape) for m in arr]) > 0.5
    arr = arr.astype(np.float32)

    n_in = len(arr)
    sc = np.ones((n_in,), dtype=np.float32) if scores is None else _score_array(scores)
    if len(sc) != n_in:
        sc = np.ones((n_in,), dtype=np.float32)
    cl = np.zeros((n_in,), dtype=np.float32) if classes is None else np.asarray(classes, dtype=np.float32).reshape(-1)
    if len(cl) != n_in:
        cl = np.zeros((n_in,), dtype=np.float32)

    keep = np.flatnonzero(arr.reshape(n_in, -1).max(axis=1) > 0.5)
    if len(keep) == 0:
        return None
    arr, sc, cl = arr[keep], sc[keep], cl[keep]
    boxes = []
    polygons = []
    for mask in arr:
        ys, xs = np.where(mask > 0.5)
        if len(xs):
            boxes.append([float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())])
        contours, _ = cv2.findContours(
            (mask > 0.5).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        mask_polygons = []
        for contour in sorted(contours, key=cv2.contourArea, reverse=True):
            if len(contour) < 3:
                continue
            epsilon = 0.001 * cv2.arcLength(contour, True)
            approx = cv2.approxPolyDP(contour, epsilon, True)
            if len(approx) >= 3:
                mask_polygons.append(approx.reshape(-1, 2).astype(np.int32))
        polygons.append(mask_polygons)
    return ModelOutput(
        kind="annotations",
        payload={
            "boxes": np.asarray(boxes, dtype=np.float32).reshape(-1, 4),
            "scores": np.asarray(sc, dtype=np.float32),
            "classes": np.asarray(cl, dtype=np.float32),
            "masks": arr,
            # Annotation post-processing consumes polygon rings.  Official SAM
            # produces masks, so derive the rings once at the shared boundary
            # instead of leaving every official adapter unusable by the app.
            "polygons": polygons,
            "names": names if names is not None else {0: "object"},
            "orig_img": image,
        },
        model_id=model_type,
        task=task,
    )


def best_result(masks, scores):
    """Pick the highest-scoring prompt candidate from official SAM output."""
    arr = _mask_array(masks)
    sc = _score_array(scores)
    if len(arr) == 0:
        return None, None
    if len(sc) != len(arr):
        sc = np.ones((len(arr),), dtype=np.float32)
    idx = int(np.argmax(sc)) if len(sc) else 0
    return arr[idx:idx + 1], sc[idx:idx + 1]


def empty_image_cache():
    return {"image": None, "features": None}


def same_image(cached, image) -> bool:
    if cached is None:
        return False
    if cached is image:
        return True
    try:
        return cached.shape == image.shape and np.array_equal(cached, image)
    except Exception:
        return False


def clear_torch_cache():
    try:
        gc_collect()
    except Exception:
        pass


def gc_collect():
    import gc
    gc.collect()
    try:
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
