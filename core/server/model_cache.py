# SPDX-License-Identifier: MIT
"""服务端模型缓存：`model_id` -> 一个已加载的 wrapper 实例。

服务端与客户端跑的是**同一个 wrapper、同一段创建逻辑**
（`ModelFactory.create`），所以这里没有"后端种类"分支，只有三步：

1. 用 `model_source.model_info(model_id)` 拿到类型/实例的声明（tasks、img_size）；
2. 首次请求时 `ModelFactory.create(model_id)` 并缓存；
3. `predict()` 后交给 `serialize.results_to_payload` 压平成 JSON。

同一个 model_id 只构造一次（与客户端 ModelRuntime 的意图一致），推理串行执行。
"""

from __future__ import annotations

import inspect
import threading
from typing import Any, Dict, List, Optional

from core.common.task_registry import task_registry
from .backends import BackendError, BackendUnavailable, RequestError
from .model_source import available_models, create_model, model_ids, model_info
from .serialize import results_to_payload

#: 请求里的任务名 -> 客户端任务 id（det/seg/obb/kpt/cls/caption）
TASK_ALIASES = {
    "detect": "det", "detection": "det", "detector": "det",
    "object_detection": "det", "det_count": "det", "count_box": "det",
    "seg": "seg", "segment": "seg", "segmentation": "seg", "mask": "seg",
    "referring": "seg", "visual_prompt": "seg", "freeform": "seg",
    "obb": "obb", "rotated": "obb", "rotated_box": "obb",
    "kpt": "kpt", "keypoint": "kpt", "keypoints": "kpt", "pose": "kpt",
    "point": "kpt", "points": "kpt", "key_point": "kpt",
    "count_point": "kpt",
    "cls": "cls", "classify": "cls", "classification": "cls",
    "image_classification": "cls",
    "caption": "caption", "describe": "caption", "description": "caption",
    "ocr": "ocr", "occ": "ocr", "text": "ocr",
    "matting": "matting", "alpha": "matting", "refine": "refine",
}


#: 模型专属能力名（不是标注任务类型）：注册表里声明为不可标注的任务也会并入此集合
_MODEL_ONLY_FALLBACK = frozenset({
    "matting", "ocr", "freeform", "refine", "visual_prompt",
})


def model_only_tasks() -> frozenset:
    """模型专属任务集合：注册表里标注为不可标注的任务 + 内置模型能力名。

    能不能做由 wrapper 决定，不受清单 tasks 限制（清单 tasks 描述的是
    「能标注哪些任务类型」）。动态计算以便插件注册新任务后立即生效。
    """
    extra = {t.id for t in task_registry.all()
             if not getattr(t, "annotatable", True)}
    return frozenset(_MODEL_ONLY_FALLBACK | extra)


#: 兼容旧引用（模块导入时的快照，内部判断请用 model_only_tasks()）
MODEL_ONLY_TASKS = model_only_tasks()


def normalize_task(task: Any) -> str:
    """把请求里的任务名归一成客户端任务 id（未知保持原样的小写）。"""
    key = str(task or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not key:
        return ""
    canonical = task_registry.canonical(key)
    if canonical != key:
        return canonical
    return TASK_ALIASES.get(key, key)


def _accepts(func: Any, name: str) -> bool:
    """wrapper 的 predict 是否接受某个关键字参数（含 **kwargs）。"""
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return False
    if name in params:
        return True
    return any(p.kind == p.VAR_KEYWORD for p in params.values())


class ServerModel:
    """一个 model_id 的 wrapper 实例（与本地同一个 create + 懒加载 + 串行推理）。"""

    def __init__(self, model_id: str, info: Optional[dict] = None) -> None:
        self.model_id = str(model_id or "")
        info = dict(info or model_info(self.model_id) or {})
        self.info = info
        self.type_id = str(info.get("type") or self.model_id)
        self.tasks = [str(t) for t in (info.get("tasks") or [])]
        self.img_size = int(info.get("img_size") or 640)
        self._model: Optional[Any] = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    # -- 加载 ---------------------------------------------------------
    def _ensure(self) -> Any:
        if self._model is not None:
            return self._model
        self._model = create_model(self.model_id)     # 失败抛 BackendUnavailable
        return self._model

    # -- 推理 ---------------------------------------------------------
    def supports(self, task: str) -> bool:
        if not self.tasks:
            return True
        wanted = normalize_task(task) or normalize_task(self.tasks[0])
        if wanted in model_only_tasks():
            return True
        return wanted in {normalize_task(item) for item in self.tasks}

    def predict(self, image: Any, task: str, prompts: dict) -> Dict[str, Any]:
        """执行一次推理并返回响应字段；异常转为 422/500/501。"""
        prompts = dict(prompts or {})
        task = str(task or "").strip()
        if task and not self.supports(task):
            raise RequestError("模型 %s 不支持任务 %r（支持：%s）"
                               % (self.model_id, task, ", ".join(self.tasks) or "全部"))
        with self._lock:
            model = self._ensure()
            kwargs: Dict[str, Any] = {
                "bboxes": prompts.get("boxes") or prompts.get("bboxes") or None,
                "points": prompts.get("points") or None,
                "labels": prompts.get("labels") or None,
                "texts": prompts.get("texts") or prompts.get("text") or None,
                "conf": float(prompts.get("conf") or 0.5),
                "img_size": self.img_size,
            }
            if _accepts(model.predict, "task"):
                kwargs["task"] = task
            try:
                results = model.predict(image, **kwargs)
            except RequestError:
                raise
            except BackendUnavailable:
                raise
            except Exception as exc:  # noqa: BLE001
                raise BackendError("模型 %r 推理失败：%s" % (self.model_id, exc))
        return results_to_payload(results)


class ModelCache:
    """model_id -> ServerModel（线程安全；首次取用时只构造对象，不加载权重）。"""

    def __init__(self) -> None:
        self._items: Dict[str, ServerModel] = {}
        self._lock = threading.Lock()

    def ids(self) -> List[str]:
        return model_ids()

    def details(self) -> List[Dict[str, Any]]:
        return available_models()

    def get(self, model_id: str) -> ServerModel:
        key = str(model_id or "").strip()
        info = model_info(key)
        if info is None:
            available = self.ids()
            raise BackendUnavailable("未知 model_id：%r（可用：%s）"
                                     % (key, ", ".join(available) or "无"))
        with self._lock:
            item = self._items.get(key)
            if item is None:
                item = ServerModel(key, info)
                self._items[key] = item
            return item

    def loaded_ids(self) -> List[str]:
        with self._lock:
            return sorted(mid for mid, item in self._items.items() if item.loaded)
