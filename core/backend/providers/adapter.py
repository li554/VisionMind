# SPDX-License-Identifier: AGPL-3.0-or-later
"""本地数据结构 <-> 远端 JSON 协议适配（packaging-plan.md P6）

远端服务按以下契约通信（自建推理服务实现同一契约）：

请求  POST {endpoint}/v1/segment
{
  "schema": 1,
  "task": "text" | "example",          # 文本模式 / 示例模式
  "query_images": ["<base64 png>", ...],
  "texts": ["scratch", ...],            # 文本模式
  "support_images": ["<base64 png>"],   # 示例模式
  "support_infos": {"boxes": [...], "polygons": [...]},
  "rules": {...},                       # 可选
  "params": {"conf": 0.5, "model_type": "sam3", "mode": "reuse",
             "refine": true, "smooth": false, "smooth_epsilon": 0.001,
             "img_size": 640}
}

响应  200
{
  "schema": 1,
  "images": [
    {"instances": [
        {"polygons": [[x,y], ...],      # 单轮廓（多轮廓已合并），查询图坐标系
         "bbox": [cx, cy, w, h],        # 可选，xywh；缺省时本地由轮廓推导
         "cls": 0,                      # 可选，命中提示词索引（文本模式类别映射）
         "conf": 0.92},                 # 可选
     ...],
     "names": {"0": "scratch"}}         # 可选，类别表
  ]
}

约定：instances 坐标必须位于**原查询图坐标系**（服务端自行完成拼接/切片并还原）。
"""
import base64
import json

import cv2
import numpy as np

from .base import ProviderError


# ---------------- 请求侧 ----------------

def encode_image(img) -> str:
    """numpy 图像 -> base64 PNG（无损，避免压缩影响掩码精度）。"""
    if img is None:
        raise ProviderError("CLOUD_BAD_REQUEST", "待推理图像为空")
    arr = np.asarray(img)
    if arr.ndim == 2:
        arr = cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
    elif arr.ndim == 3 and arr.shape[2] == 4:
        arr = cv2.cvtColor(arr, cv2.COLOR_BGRA2BGR)
    ok, buf = cv2.imencode(".png", arr)
    if not ok:
        raise ProviderError("CLOUD_BAD_REQUEST", "图像编码失败")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def encode_request(**kw) -> dict:
    """unified_inference 入参 -> 远端请求 payload（白名单参数，其余丢弃）。"""
    texts = kw.get("texts")
    if isinstance(texts, str):
        texts = [t.strip() for t in texts.split(",") if t.strip()]
    support_images = kw.get("support_images") or []

    payload = {
        "schema": 1,
        "task": "text" if texts else "example",
        "query_images": [encode_image(img) for img in (kw.get("query_images") or [])],
    }
    if texts:
        payload["texts"] = list(texts)
    if support_images:
        payload["support_images"] = [encode_image(img) for img in support_images]
        payload["support_infos"] = kw.get("support_infos") or {"boxes": [], "polygons": []}
    if kw.get("rules") is not None:
        payload["rules"] = kw["rules"]
    params = {}
    for key in ("conf", "model_type", "mode", "refine", "smooth",
                "smooth_epsilon", "img_size", "geom_label"):
        if kw.get(key) is not None:
            params[key] = kw[key]
    payload["params"] = params
    return payload


def request_to_json(payload: dict) -> str:
    """payload -> JSON 文本（容错：不可序列化的值降级为字符串）。"""
    return json.dumps(payload, ensure_ascii=False, default=str)


# ---------------- 响应侧 ----------------

class _Arr:
    """仿 torch.Tensor 的最小外壳：满足 .cpu().numpy() 调用链。"""

    def __init__(self, arr):
        self._a = np.asarray(arr)

    def cpu(self):
        return self

    def numpy(self):
        return self._a


class _Boxes:
    """仿 Ultralytics Boxes：xywh / cls / conf 三个张量属性。"""

    def __init__(self, xywh, cls=None, conf=None):
        self.xywh = _Arr(xywh)
        self.cls = _Arr(cls) if cls is not None else None
        self.conf = _Arr(conf) if conf is not None else None


class RemoteResult:
    """远端结果对象：暴露 process_mask_results 所需的 polygons/boxes/names。"""

    def __init__(self, polygons, boxes=None, names=None):
        self.polygons = polygons      # [[contour(Nx2)], ...] 每实例一项
        self.boxes = boxes            # _Boxes 或 None
        self.names = names or {}
        self.masks = None


def decode_results(data) -> list:
    """远端响应 JSON -> 与本地一致的 all_results 结构。

    all_results[i] = [RemoteResult]（单结果对象承载该图全部实例），
    与本地 example_predict 返回的 Ultralytics Results 列表同构。
    """
    if not isinstance(data, dict) or not isinstance(data.get("images"), list):
        raise ProviderError("CLOUD_BAD_RESPONSE", "响应缺少 images 数组")
    images = data["images"]
    all_results = []
    for i, node in enumerate(images):
        if not isinstance(node, dict):
            raise ProviderError("CLOUD_BAD_RESPONSE", "images[%d] 不是对象" % i)
        instances = node.get("instances") or []
        if not isinstance(instances, list):
            raise ProviderError("CLOUD_BAD_RESPONSE", "images[%d].instances 不是数组" % i)

        polygons, xywhs, clss, confs = [], [], [], []
        all_have_cls = bool(instances)
        all_have_conf = bool(instances)
        for inst in instances:
            pts = inst.get("polygons") or []
            contour = np.asarray(pts, dtype=np.int32).reshape(-1, 2) if len(pts) else \
                np.zeros((0, 2), dtype=np.int32)
            polygons.append([contour] if len(contour) > 0 else [])

            bbox = inst.get("bbox")
            if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
                xywhs.append([float(v) for v in bbox])
            else:
                # 服务端未给 bbox：由轮廓推导，保住 cls 类别映射链路
                if len(contour) >= 3:
                    x, y, w, h = cv2.boundingRect(contour.astype(np.float32))
                    xywhs.append([float(x + w / 2), float(y + h / 2), float(w), float(h)])
                else:
                    xywhs.append([0.0, 0.0, 0.0, 0.0])

            if isinstance(inst.get("cls"), (int, float)):
                clss.append(int(inst["cls"]))
            else:
                all_have_cls = False
            if isinstance(inst.get("conf"), (int, float)):
                confs.append(float(inst["conf"]))
            else:
                all_have_conf = False

        boxes = None
        if xywhs:
            boxes = _Boxes(
                xywhs,
                cls=clss if all_have_cls else None,
                conf=confs if all_have_conf else None,
            )
        names_raw = node.get("names") or {}
        try:
            names = {int(k): v for k, v in names_raw.items()}
        except (TypeError, ValueError):
            names = {}
        all_results.append([RemoteResult(polygons, boxes=boxes, names=names)])
    return all_results
