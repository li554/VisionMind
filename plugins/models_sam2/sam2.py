# SPDX-License-Identifier: MIT
"""SAM 2 adapter backed by Meta's official ``sam2`` package.

The ONNX variants live in ``sam2_onnx.py`` and stay independent.  No model
weights are bundled here: only official download links are catalogued.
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


# File names can be changed locally, so detect the official checkpoint
# generation before choosing Hydra config.  2.1 added the spatial no-object
# embedding and its object pointer projection; 2.0 checkpoints lack both.
SAM2_VARIANTS = {
    "sam2_b": {
        "2.1": ("configs/sam2.1/sam2.1_hiera_b+.yaml", "sam2.1_hiera_base_plus.pt"),
        "2.0": ("configs/sam2/sam2_hiera_b+.yaml", "sam2_hiera_b+.pt"),
    },
    "sam2_l": {
        "2.1": ("configs/sam2.1/sam2.1_hiera_l.yaml", "sam2.1_hiera_large.pt"),
        "2.0": ("configs/sam2/sam2_hiera_l.yaml", "sam2_hiera_large.pt"),
    },
}
SAM2_21_MARKERS = ("no_obj_embed_spatial", "obj_ptr_tpos_proj")


class SAM2Wrapper(ModelInterface):
    """Official SAM 2.1 image predictor wrapper (Hiera B+ / L checkpoints)."""

    OFFICIAL_REPO = "https://github.com/facebookresearch/sam2"
    OFFICIAL_WEIGHTS = "https://github.com/facebookresearch/sam2#model-checkpoints"

    def __init__(self, model_type: str = "sam2_b"):
        self.model_type = model_type
        self.predictor = None
        self.model = None
        self.device = "cpu"
        self.checkpoint_family = ""
        self.last_error = ""
        self._cached_image = None
        self._last_rgb = None

    def _variant(self, family: str = "2.1"):
        key = str(self.model_type or "")
        if key in SAM2_VARIANTS:
            return SAM2_VARIANTS[key].get(family)
        for short, variants in SAM2_VARIANTS.items():
            if key.endswith("_" + short):
                return variants.get(family)
        return None

    def _checkpoint_family(self, torch_module, weight_path: str) -> str:
        try:
            checkpoint = torch_module.load(
                weight_path, map_location="cpu", weights_only=False)
        except TypeError:
            # Older PyTorch releases predate the weights_only argument.
            checkpoint = torch_module.load(weight_path, map_location="cpu")
        state = checkpoint.get("model", checkpoint) if isinstance(checkpoint, dict) else checkpoint
        keys = state.keys() if hasattr(state, "keys") else ()
        if any(marker in key for key in keys for marker in SAM2_21_MARKERS):
            return "2.1"
        return "2.0"

    def load(self, weight_path: str) -> bool:
        try:
            import torch
            from sam2.build_sam import build_sam2
            from sam2.sam2_image_predictor import SAM2ImagePredictor
        except Exception as exc:  # noqa: BLE001
            self.last_error = (
                f"缺少官方 SAM 2 推理依赖: {exc}。请安装 {self.OFFICIAL_REPO} "
                "（并在安装目录运行 pip install -e .，同时安装 torch）"
            )
            return False
        try:
            if not weight_path or not os.path.isfile(weight_path):
                raise FileNotFoundError(
                    f"未找到 SAM 2 权重: {weight_path or '(空)'}。请从官方页面下载 .pt 权重: {self.OFFICIAL_WEIGHTS}")
            family = self._checkpoint_family(torch, weight_path)
            pair = self._variant(family)
            if pair is None:
                raise ValueError(f"不支持的 SAM 2 型号: {self.model_type}")
            config_name, _filename = pair
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            self.model = build_sam2(config_name, ckpt_path=weight_path, device=self.device, mode="eval")
            self.predictor = SAM2ImagePredictor(self.model)
            self.checkpoint_family = family
            self._cached_image = None
            self._last_rgb = None
            self.last_error = ""
            return True
        except Exception as exc:  # noqa: BLE001
            self._reset_handles()
            self.last_error = str(exc)
            return False

    def _reset_handles(self):
        self.predictor = None
        self.model = None
        self.checkpoint_family = ""
        self._cached_image = None
        self._last_rgb = None

    def _set_image_if_needed(self, image: np.ndarray, rgb: np.ndarray):
        if self.predictor is None:
            raise RuntimeError("SAM 2 模型尚未加载")
        if same_image(self._cached_image, image):
            return
        self.predictor.set_image(rgb)
        self._cached_image = np.array(image, copy=True)
        self._last_rgb = rgb

    def get_features(self, image: np.ndarray):
        rgb = image_to_rgb(image)
        self._set_image_if_needed(image, rgb)
        # SAM 2's predictor has no public ``features`` attribute; its public
        # embedding accessor reads ``_features['image_embed']`` for us.
        return self.predictor.get_image_embedding()

    def reset_cache(self):
        self._cached_image = None
        self._last_rgb = None
        if self.predictor is not None:
            try:
                self.predictor.reset_predictor()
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
