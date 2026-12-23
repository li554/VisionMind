# SPDX-License-Identifier: MIT
"""SAM 3 adapter backed by Meta's official ``sam3`` package.

SAM 3 is distributed under Meta's SAM License, not an open-source license.
The optional ``models_sam3`` plugin is therefore independently selectable,
and VisionMind neither ships nor redistributes its weights.
"""
from __future__ import annotations

from contextlib import nullcontext
import os

import numpy as np

from core.backend.models.base import ModelInterface
from core.backend.models.sam_support import boxes_xyxy, build_output, gc_collect, image_to_rgb, same_image


class SAM3Wrapper(ModelInterface):
    """Official SAM 3 image model with text and geometric box prompts."""

    OFFICIAL_REPO = "https://github.com/facebookresearch/sam3"
    OFFICIAL_WEIGHTS = "https://huggingface.co/facebook/sam3"
    LICENSE_NOTE = "SAM 3 权重与官方代码适用 Meta SAM License（非开源 MIT/Apache），需要先完成 Hugging Face 授权。"

    def __init__(self, model_type: str = "sam3"):
        self.model_type = model_type
        self.model = None
        self.processor = None
        self.device = "cpu"
        self.last_error = ""
        self._cached_image = None
        self._state = None

    def load(self, weight_path: str) -> bool:
        try:
            import torch
            from sam3.model_builder import build_sam3_image_model
            from sam3.model.sam3_image_processor import Sam3Processor
        except Exception as exc:  # noqa: BLE001
            self.last_error = (
                f"缺少官方 SAM 3 推理依赖: {exc}。请安装 {self.OFFICIAL_REPO}，"
                f"并确认已获得权重访问授权。{self.LICENSE_NOTE}")
            return False
        try:
            if not weight_path or not os.path.isfile(weight_path):
                raise FileNotFoundError(
                    f"未找到 SAM 3 权重: {weight_path or '(空)'}。请从官方仓库下载并登录授权后获取: "
                    f"{self.OFFICIAL_WEIGHTS}。{self.LICENSE_NOTE}")
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            self.model = build_sam3_image_model(
                checkpoint_path=weight_path, load_from_HF=False, device=self.device, eval_mode=True)
            self.processor = Sam3Processor(self.model, device=self.device)
            self._cached_image = None
            self._state = None
            self.last_error = ""
            return True
        except Exception as exc:  # noqa: BLE001
            self._reset_handles()
            self.last_error = str(exc)
            return False

    def _reset_handles(self):
        self.model = None
        self.processor = None
        self._cached_image = None
        self._state = None

    def _set_image_if_needed(self, image: np.ndarray):
        if self.processor is None:
            raise RuntimeError("SAM 3 模型尚未加载")
        if same_image(self._cached_image, image):
            return
        from PIL import Image

        rgb = image_to_rgb(image)
        with self._inference_context():
            state = self.processor.set_image(Image.fromarray(rgb))
        self._state = state
        self._cached_image = np.array(image, copy=True)

    def _inference_context(self):
        """Official SAM 3 examples run image/text heads under CUDA bf16 autocast.

        Its fused first ViT MLP emits bf16 while the next projection is fp32;
        autocast is therefore required for consistent inference and reduced
        memory.  Keep it scoped to forward calls rather than leaking a global
        ``torch.autocast(...).__enter__()`` into the rest of the application.
        """
        if self.device not in ("cuda", "cpu"):
            return nullcontext()
        import torch

        # The fused first ViT MLP always emits bf16, including on CPU-only
        # machines; the matching autocast is required on either backend.
        return torch.autocast(device_type=self.device, dtype=torch.bfloat16)

    def get_features(self, image: np.ndarray):
        self._set_image_if_needed(image)
        return self._state.get("backbone_out") if isinstance(self._state, dict) else self._state

    def reset_cache(self):
        self._cached_image = None
        if isinstance(self._state, dict):
            try:
                with self._inference_context():
                    self.processor.reset_all_prompts(self._state)
            except Exception:  # noqa: BLE001
                pass

    def _fresh_state(self):
        # reset_all_prompts keeps backbone_out (image features) and clears previous masks/prompts.
        with self._inference_context():
            self.processor.reset_all_prompts(self._state)
        return self._state

    def _threshold(self, conf):
        try:
            threshold = float(conf)
        except Exception:  # noqa: BLE001
            threshold = 0.5
        self.processor.confidence_threshold = float(np.clip(threshold, 0.0, 1.0))

    def _copy_prompt_result(self, state):
        masks = state.get("masks") if isinstance(state, dict) else None
        if masks is None:
            return None
        if hasattr(masks, "detach"):
            masks = masks.detach().float().cpu().numpy()
        masks = np.array(masks, copy=True)
        if masks.ndim == 4 and masks.shape[1] == 1:
            masks = masks[:, 0]
        if masks.ndim == 2:
            masks = masks[None, ...]
        if masks.ndim != 3 or len(masks) == 0:
            return None
        scores = state.get("scores")
        if hasattr(scores, "detach"):
            scores = scores.detach().float().cpu().numpy()
        scores = np.ones((len(masks),), dtype=np.float32) if scores is None else np.asarray(scores, dtype=np.float32).reshape(-1)
        if len(scores) != len(masks):
            scores = np.ones((len(masks),), dtype=np.float32)
        return masks, scores

    def _merge(self, image, groups):
        mask_parts, score_parts, class_parts, names = [], [], [], {}
        for cls_idx, (text, result) in enumerate(groups):
            if result is None:
                continue
            masks, scores = result
            mask_parts.append(masks)
            score_parts.append(scores)
            class_parts.append(np.full((len(masks),), cls_idx, dtype=np.float32))
            names[cls_idx] = text
        if not mask_parts:
            return []
        output = build_output(
            self.model_type, image, np.concatenate(mask_parts, axis=0),
            scores=np.concatenate(score_parts, axis=0), classes=np.concatenate(class_parts, axis=0),
            names=names, task="segmentation")
        return [output] if output is not None else []

    def predict(self, image: np.ndarray, bboxes=None, points=None, labels=None, texts=None,
                conf=0.5, img_size=640, **kwargs):
        if self.processor is None:
            return []
        self._set_image_if_needed(image)
        self._threshold(conf)
        texts = [str(t).strip() for t in (texts or []) if str(t).strip()]
        groups = []
        if texts:
            for cls_idx, text in enumerate(texts):
                state = self._fresh_state()
                with self._inference_context():
                    self.processor.set_text_prompt(prompt=text, state=state)
                groups.append((text, self._copy_prompt_result(state)))
            return self._merge(image, groups)

        boxes = boxes_xyxy(bboxes, image.shape)
        if not boxes:
            return []
        h, w = image.shape[:2]
        for box in boxes:
            x1, y1, x2, y2 = (float(v) for v in box)
            # Official geometric prompt format: normalized [center_x, center_y, width, height].
            norm_box = [float(np.clip(((x1 + x2) / 2.0) / w, 0, 1)),
                        float(np.clip(((y1 + y2) / 2.0) / h, 0, 1)),
                        float(np.clip((x2 - x1) / w, 0, 1)),
                        float(np.clip((y2 - y1) / h, 0, 1))]
            state = self._fresh_state()
            with self._inference_context():
                self.processor.add_geometric_prompt(box=norm_box, label=True, state=state)
            groups.append(("object", self._copy_prompt_result(state)))
        return self._merge(image, groups)

    def release(self):
        self._reset_handles()
        gc_collect()
