# SPDX-License-Identifier: MIT
"""服务端基础设施：请求体图片解码、错误类型、契约桩模型。

模型实现不在这里——服务端直接复用客户端插件清单里声明的 wrapper
（同一个 `ModelInterface`），见 `core/server/model_source.py` 与
`core/server/model_cache.py`。本文件只保留与具体模型无关的部分，
因此只依赖 numpy + cv2（桩模型自带轻量结果对象，不拉 torch）。
"""

from __future__ import annotations

import base64
from typing import Any, List, Optional

import cv2
import numpy as np

from .serialize import mask_bbox, mask_to_png  # noqa: F401  兼容旧导入
from core.common.model_output import ModelOutput

#: 单张图片 base64 解码后的上限（字节）
MAX_IMAGE_BYTES = 20 * 1024 * 1024


class BackendError(RuntimeError):
    """推理失败（服务端内部错误，映射 500）。"""


class BackendUnavailable(RuntimeError):
    """模型不可用：缺依赖、缺权重、未安装（映射 501）。"""


class RequestError(ValueError):
    """请求本身有问题（映射 422）。"""


def decode_image(image_b64: str) -> np.ndarray:
    """base64 -> BGR ndarray；失败抛 RequestError。"""
    if not image_b64:
        raise RequestError("image 为空")
    #: base64 膨胀 4/3，先按字符数快速拒绝，避免先解码几十 MB
    if len(image_b64) > int(MAX_IMAGE_BYTES * 4 / 3) + 8:
        raise RequestError("image 过大：base64 %d 字符（解码上限 %d 字节）"
                           % (len(image_b64), MAX_IMAGE_BYTES))
    try:
        raw = base64.b64decode(image_b64)
    except Exception as exc:  # noqa: BLE001
        raise RequestError("image 不是合法 base64") from exc
    if not raw:
        raise RequestError("image 解码后为空")
    if len(raw) > MAX_IMAGE_BYTES:
        raise RequestError("image 过大：%d 字节（上限 %d）" % (len(raw), MAX_IMAGE_BYTES))
    buf = np.frombuffer(raw, dtype=np.uint8)
    img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
    if img is None:
        raise RequestError("image 不是可解码的图片")
    return img


class StubModel:
    """契约桩：不加载任何权重，按固定比例返回一个框 + 一张掩码。

    用于联调、契约测试与演示（配置里 `"type": "stub"`）。
    """

    model_type = "stub"
    type = "plain"
    img_size = 640

    def load(self, weight_path: str = "") -> bool:
        self._loaded = True
        return True

    def predict(self, image: np.ndarray, bboxes=None, points=None, labels=None,
                texts=None, conf: float = 0.5, img_size: int = 640,
                **kwargs) -> List[Any]:
        height, width = image.shape[:2]
        x1, y1 = int(width * 0.2), int(height * 0.2)
        x2, y2 = int(width * 0.8), int(height * 0.8)
        if x2 <= x1 or y2 <= y1:
            return []
        mask = np.zeros((height, width), dtype=np.uint8)
        mask[y1:y2, x1:x2] = 1
        polygon = [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
        return [ModelOutput(
            kind="annotations",
            payload={
                "boxes": np.array([[x1, y1, x2, y2]], dtype=np.float32),
                "scores": np.array([0.9], dtype=np.float32),
                "classes": np.array([0], dtype=np.float32),
                "masks": np.stack([mask]),
                "names": {0: "object"},
                "polygons": [polygon],
                "points": [[(x1 + x2) / 2.0, (y1 + y2) / 2.0]],
                "texts": ["stub"],
                "orig_img": None,
            },
            model_id=self.model_type,
            task="segment",
        )]
