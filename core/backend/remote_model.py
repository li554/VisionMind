# SPDX-License-Identifier: MIT
"""远端推理模型：把 HTTP 服务当作一个 ModelInterface 使用。

用途：客户端「远程服务器」列表里那台机器的模型（id 形如 remote:<服务器>:<模型>）
由 ModelFactory 构造成 RemoteModel，上层（BaseSegmentor / 标注服务 / Agent）
无需任何改动即可用远端算力推理。
协议（POST <base>/v1/run）：

    {"model_id": "...", "task": "segment", "image": "<base64 png>", "prompts": {...}}

    响应 {"boxes": [[x1,y1,x2,y2], ...], "scores": [...], "classes": [...],
          "points": [[x,y], ...], "masks": [[[0/1, ...]]] | ["<base64 png>", ...]}

本模块只用标准库（urllib），不引入新依赖；图像编码用项目已有的 cv2。
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

import cv2

from .models.base import ModelInterface, ModelOutput
from .remote_servers import normalize_base_url

#: 远端令牌环境变量默认名（服务器条目可用自己的 token_env 覆盖）
DEFAULT_REMOTE_TOKEN = "VISIONMIND_REMOTE_TOKEN"


class RemoteModelError(RuntimeError):
    """远端推理失败（网络、状态码、响应格式）。"""


class RemoteModelClient:
    """最小 HTTP 客户端：POST /v1/run。"""

    def __init__(self, base_url: str, token: Optional[str] = None, timeout: float = 60.0,
                 allow_insecure: bool = False) -> None:
        normalized = normalize_base_url(base_url, allow_insecure=allow_insecure)
        if not normalized:
            raise RemoteModelError(
                "远端地址不合法：必须使用 HTTPS（明文 HTTP 仅允许 localhost，"
                "或显式 allow_insecure）")
        self.base_url = normalized
        self.token = token or ""
        self.timeout = timeout

    def endpoint(self) -> str:
        return f"{self.base_url}/v1/run"

    def run(self, model_id: str, task: str, image_bytes: bytes,
            prompts: Optional[dict] = None) -> dict:
        payload = {
            "model_id": model_id or "",
            "task": task or "segment",
            "image": base64.b64encode(image_bytes).decode("ascii"),
            "prompts": prompts or {},
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.endpoint(), data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:300]
            except Exception:  # noqa: BLE001
                detail = ""
            raise RemoteModelError(f"远端推理失败：HTTP {exc.code} {detail}".strip())
        except Exception as exc:  # noqa: BLE001
            raise RemoteModelError(f"远端推理失败：{exc}")
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise RemoteModelError(f"远端响应不是合法 JSON：{exc}")
        if not isinstance(data, dict):
            raise RemoteModelError("远端响应格式不合法：应为 JSON 对象")
        if data.get("error"):
            raise RemoteModelError(f"远端服务返回错误：{data.get('error')}")
        return data


def _decode_mask(item: Any, shape) -> Any:
    """mask 支持嵌套数组或 base64 PNG。"""
    import numpy as np

    if isinstance(item, str):
        buf = np.frombuffer(base64.b64decode(item), dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
        if img is None:
            return np.zeros(shape or (0, 0), dtype=np.uint8)
        return (img > 127).astype(np.uint8)
    arr = np.asarray(item, dtype=np.uint8)
    return arr


class RemoteModel(ModelInterface):
    """把远端 HTTP 服务包装成 ModelInterface。"""

    def __init__(self, client: RemoteModelClient, model_id: str = "",
                 img_size: int = 640, task: str = "") -> None:
        self.client = client
        self.model_type = model_id or "remote"
        self.type = "plain"
        self.img_size = img_size
        self.task = task or ""
        self._loaded = False

    # ---- 生命周期 ----------------------------------------------------
    def load(self, weight_path: str = "") -> bool:
        if not self.client.base_url:
            raise RemoteModelError(f"{self.model_type}: 未配置远端地址")
        self._loaded = True
        return True

    def release(self) -> None:
        self._loaded = False

    def reset_cache(self) -> None:
        pass

    # ---- 推理 --------------------------------------------------------
    def predict(self, image, bboxes=None, points=None, labels=None, texts=None,
                conf: float = 0.5, img_size: int = 640, task: str = "", **kwargs) -> List[Any]:
        if image is None:
            raise RemoteModelError(f"{self.model_type}: 输入图像为空")
        ok, buf = cv2.imencode(".png", image)
        if not ok:
            raise RemoteModelError(f"{self.model_type}: 图像编码失败")
        prompts: Dict[str, Any] = {}
        if bboxes is not None:
            prompts["boxes"] = [[float(v) for v in box] for box in bboxes]
        if points is not None:
            prompts["points"] = [[float(v) for v in pt] for pt in points]
        if labels is not None:
            prompts["labels"] = [int(v) for v in labels]
        if texts is not None:
            prompts["texts"] = [str(t) for t in texts]
        if conf is not None:
            prompts["conf"] = float(conf)

        # 推理失败直接抛出 RemoteModelError，由上层显示错误；不能伪装成「无检测」。
        data = self.client.run(self.model_type, task or self.task or "segment",
                               buf.tobytes(), prompts)
        return self._to_results(data, image)

    def _to_results(self, data: dict, image) -> List[Any]:
        import numpy as np

        if not isinstance(data, dict):
            raise RemoteModelError("远端响应格式不合法：应为 JSON 对象")
        if data.get("error"):
            raise RemoteModelError(f"远端服务返回错误：{data.get('error')}")
        if not any(key in data for key in ("boxes", "masks", "polygons")):
            # 没有结果字段的响应（例如空对象）是协议错误/推理失败，不能当作无检测。
            raise RemoteModelError("远端响应缺少检测结果字段（boxes/masks/polygons）")
        boxes = data.get("boxes") or []
        scores = data.get("scores") or data.get("conf") or [1.0] * len(boxes)
        classes = data.get("classes") or data.get("cls") or [0] * len(boxes)
        masks = data.get("masks") or []
        polygons = [list(p) for p in (data.get("polygons") or [])] or None
        results = []
        if boxes or masks or polygons:
            h, w = (image.shape[0], image.shape[1]) if hasattr(image, "shape") else (0, 0)
            mask_arr = None
            if masks:
                decoded = [_decode_mask(m, (h, w)) for m in masks]
                if decoded and all(getattr(d, "shape", None) is not None for d in decoded):
                    mask_arr = np.stack(decoded).astype(np.uint8)
            results.append(ModelOutput(
                kind="annotations",
                payload={
                    "boxes": np.asarray(boxes, dtype=np.float32).reshape(-1, 4),
                    "scores": np.asarray(scores, dtype=np.float32).reshape(-1),
                    "classes": np.asarray(classes, dtype=np.float32).reshape(-1),
                    "masks": mask_arr,
                    "names": {0: "object"},
                    "polygons": polygons,
                    "orig_img": image,
                },
                model_id=self.model_type,
                task=self.task or "",
            ))
        return results
