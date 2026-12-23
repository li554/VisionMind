# SPDX-License-Identifier: MIT
import torch
import numpy as np
from abc import ABC, abstractmethod
from typing import List, Any, Optional

from core.common.model_output import ModelOutput


def _as_numpy(value):
    """把结果字段统一成 numpy（兼容 torch tensor / 列表 / None）。"""
    if value is None:
        return None
    if hasattr(value, "detach"):
        return value.detach().cpu().numpy()
    return np.asarray(value)


def _boxes_from_masks(masks: np.ndarray) -> np.ndarray:
    """从 (N, H, W) 掩码生成 xyxy 框（全零掩码跳过）。"""
    boxes = []
    if masks is not None and masks.ndim == 3:
        for mask in masks:
            ys, xs = np.where(mask > 0)
            if len(ys) and len(xs):
                boxes.append([float(xs.min()), float(ys.min()),
                              float(xs.max()), float(ys.max())])
    return np.asarray(boxes, dtype=np.float32).reshape(-1, 4)


def coerce_model_outputs(results, model_id: str = "", task: str = "segmentation",
                         image=None) -> List[ModelOutput]:
    """把模型预测返回值归一化为 ``ModelOutput`` 列表。

    兼容两类输入：

    - 已经是 ``ModelOutput`` 的结果原样返回；
    - 第三方（Ultralytics）``Results`` 之类的对象，按 duck typing 取
      ``boxes`` / ``masks`` / ``names`` / ``orig_img`` / ``obb`` 转成
      ``kind="annotations"`` 的 ``ModelOutput``。

    统一的输出容器让核心的 ``BaseSegmentor.predict`` 与标注服务只需处理
    ``.payload``，不再依赖某个具体推理库的结果类型。
    """
    outputs: List[ModelOutput] = []
    for result in results or []:
        if isinstance(result, ModelOutput):
            outputs.append(result)
            continue

        boxes_obj = getattr(result, "boxes", None)
        xyxy = _as_numpy(getattr(boxes_obj, "xyxy", None)) if boxes_obj is not None else None
        scores = _as_numpy(getattr(boxes_obj, "conf", None)) if boxes_obj is not None else None
        classes = _as_numpy(getattr(boxes_obj, "cls", None)) if boxes_obj is not None else None
        if xyxy is None:
            xyxy = np.empty((0, 4), dtype=np.float32)
        else:
            xyxy = np.asarray(xyxy, dtype=np.float32).reshape(-1, 4)

        masks_obj = getattr(result, "masks", None)
        masks = None
        if masks_obj is not None:
            masks = _as_numpy(getattr(masks_obj, "data", masks_obj))
            if masks is not None:
                masks = np.asarray(masks, dtype=np.float32)
                if masks.ndim == 4 and masks.shape[1] == 1:
                    masks = masks[:, 0]
        if len(xyxy) == 0 and masks is not None and masks.ndim == 3 and len(masks):
            xyxy = _boxes_from_masks(masks)

        n = len(xyxy)
        if scores is None or len(np.atleast_1d(scores)) != n:
            scores = np.ones(n, dtype=np.float32)
        else:
            scores = np.asarray(scores, dtype=np.float32).reshape(-1)
        if classes is None or len(np.atleast_1d(classes)) != n:
            classes = np.zeros(n, dtype=np.float32)
        else:
            classes = np.asarray(classes, dtype=np.float32).reshape(-1)

        obb_obj = getattr(result, "obb", None)
        obb_xyxyxyxy = _as_numpy(getattr(obb_obj, "xyxyxyxy", None)) if obb_obj is not None else None
        if obb_xyxyxyxy is not None:
            obb_xyxyxyxy = np.asarray(obb_xyxyxyxy, dtype=np.float32)

        names = getattr(result, "names", None) or {}
        orig_img = getattr(result, "orig_img", None)
        if orig_img is None:
            orig_img = image

        outputs.append(ModelOutput(
            kind="annotations",
            payload={
                "boxes": xyxy,
                "scores": scores,
                "classes": classes,
                "masks": masks,
                "names": names,
                "polygons": None,
                "obb_xyxyxyxy": obb_xyxyxyxy,
                "orig_img": orig_img,
            },
            model_id=model_id or "",
            task=task or "",
        ))
    return outputs


class ModelInterface(ABC):
    """统一的模型接口"""
    model_type: str = ""
    type: str = "example"
    img_size: int = 640

    @abstractmethod
    def load(self, weight_path: str) -> bool:
        pass

    def get_features(self, image: np.ndarray) -> torch.Tensor:
        """提取图像特征"""
        pass

    @abstractmethod
    def predict(self, image: np.ndarray, bboxes=None, points=None, labels=None, texts=None, conf=0.5, img_size=640, **kwargs) -> List[Any]:
        pass

    @abstractmethod
    def release(self):
        """释放模型资源"""
        pass

    @abstractmethod
    def reset_cache(self):
        """重置模型推理缓存（如图像编码特征）"""
        pass
