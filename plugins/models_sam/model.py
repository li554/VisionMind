# SPDX-License-Identifier: MIT
"""SAM 1 adapter backed by Meta's official ``segment-anything`` package.

Weights are not shipped with VisionMind. Download links point to Meta's
official buckets; users install the Apache-2.0 runtime separately.
"""
from __future__ import annotations

import os

import numpy as np

from core.backend.models.base import ModelInterface
from core.backend.models.sam_support import (
    best_result,
    boxes_xyxy,
    build_output,
    first_point_group,
    gc_collect,
    image_to_rgb,
    same_image,
)


SAM1_VARIANTS = {
    "sam_b": ("vit_b", "sam_vit_b_01ec64.pth"),
    "sam_l": ("vit_l", "sam_vit_l_0b3195.pth"),
    "sam_h": ("vit_h", "sam_vit_h_4b8939.pth"),
}


class SAMWrapper(ModelInterface):
    """Official SAM 1 image predictor wrapper."""

    OFFICIAL_REPO = "https://github.com/facebookresearch/segment-anything"
    OFFICIAL_WEIGHTS = "https://github.com/facebookresearch/segment-anything#model-checkpoints"

    def __init__(self, model_type: str = "sam_b"):
        self.model_type = model_type
        self.predictor = None
        self.model = None
        self.device = "cpu"
        self.last_error = ""
        self._cached_image = None

    def _variant(self):
        key = str(self.model_type or "")
        if key in SAM1_VARIANTS:
            return SAM1_VARIANTS[key][0]
        for short, (variant, _) in SAM1_VARIANTS.items():
            if key.endswith("_" + short) or key.endswith("_" + variant):
                return variant
        return None

    def load(self, weight_path: str) -> bool:
        try:
            import torch
            from segment_anything import SamPredictor, sam_model_registry
        except Exception as exc:  # noqa: BLE001
            self.last_error = (
                f"缺少官方 SAM 推理依赖: {exc}。请安装 {self.OFFICIAL_REPO} "
                "（pip install git+https://github.com/facebookresearch/segment-anything.git）"
            )
            return False
        try:
            variant = self._variant()
            if variant is None:
                raise ValueError(f"不支持的 SAM 型号: {self.model_type}")
            if not weight_path or not os.path.isfile(weight_path):
                raise FileNotFoundError(
                    f"未找到 SAM 权重: {weight_path or '(空)'}。请从官方页面下载 .pth 权重: {self.OFFICIAL_WEIGHTS}")
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            self.model = sam_model_registry[variant](checkpoint=weight_path)
            self.model.to(device=self.device)
            self.model.eval()
            self.predictor = SamPredictor(self.model)
            self._cached_image = None
            self.last_error = ""
            return True
        except Exception as exc:  # noqa: BLE001
            self._reset_handles()
            self.last_error = str(exc)
            return False

    def _reset_handles(self):
        self.predictor = None
        self.model = None
        self._cached_image = None

    def _set_image_if_needed(self, image: np.ndarray, rgb: np.ndarray):
        if self.predictor is None:
            raise RuntimeError("SAM 模型尚未加载")
        if same_image(self._cached_image, image):
            return
        self.predictor.set_image(rgb)
        self._cached_image = np.array(image, copy=True)
        self._last_rgb = rgb

    def get_features(self, image: np.ndarray):
        rgb = image_to_rgb(image)
        self._set_image_if_needed(image, rgb)
        return self.predictor.features

    def reset_cache(self):
        self._cached_image = None
        self._last_rgb = None
        if self.predictor is not None:
            try:
                self.predictor.reset_image()
            except Exception:  # noqa: BLE001
                pass

    def predict(self, image: np.ndarray, bboxes=None, points=None, labels=None, texts=None,
                conf=0.5, img_size=640, **kwargs):
        if self.predictor is None:
            return []
        import torch

        rgb = image_to_rgb(image)
        self._set_image_if_needed(image, rgb)
        boxes = boxes_xyxy(bboxes, image.shape)
        coords, point_labels = first_point_group(points, labels, image.shape)
        if not boxes and coords is None:
            return []

        mask_parts, score_parts = [], []
        with torch.no_grad():
            if boxes:
                for i, box in enumerate(boxes):
                    p = coords if i == 0 else None
                    l = point_labels if i == 0 else None
                    masks, scores, _ = self.predictor.predict(
                        point_coords=p, point_labels=l, box=box, multimask_output=True)
                    best_mask, best_score = best_result(masks, scores)
                    if best_mask is not None:
                        mask_parts.append(best_mask)
                        score_parts.append(best_score)
            else:
                masks, scores, _ = self.predictor.predict(
                    point_coords=coords, point_labels=point_labels, box=None, multimask_output=True)
                best_mask, best_score = best_result(masks, scores)
                if best_mask is not None:
                    mask_parts.append(best_mask)
                    score_parts.append(best_score)
        if not mask_parts:
            return []
        masks = np.concatenate(mask_parts, axis=0)
        scores = np.concatenate(score_parts, axis=0)
        output = build_output(self.model_type, image, masks, scores=scores,
                              names={0: "object"}, task="segmentation")
        return [output] if output is not None else []

    def release(self):
        self._reset_handles()
        gc_collect()
