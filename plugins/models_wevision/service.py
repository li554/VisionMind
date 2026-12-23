# SPDX-License-Identifier: MIT
"""WeViSion 统一运行契约（service 层）。

插件里的所有入口（适配器、消费点、Agent 动作、界面菜单）都收敛到这里，
只暴露一个方法：

    run(model_id, task, image, query=None, boxes=None, points=None) -> dict

任务 id 与 7 类任务族见 TASKS / TASK_GROUPS：

* detection       开集目标检测
* referring       文本指代定位（GBERT 式）
* point           点提示定位
* count_box       框计数
* count_point     点计数
* ocr             文本识别
* ocr_grounding   文本定位
* segmentation    分割
* matting         抠图（alpha）

设计要点：

1. lazy：模块导入不解析权重、不 import 任何推理库；只有真正 run() 时才探测后端。
2. 串行锁：后端多为不可重入的全局状态，service 用一把 RLock 串行化推理。
3. 后台线程可选：run_async() 把任务丢进单线程池，返回 concurrent.futures.Future；
   同步契约仍是 run()。
4. 不可用即抛错：权重/库缺失时抛 WeVisOneUnavailable，绝不返回半成品 dict。
   上层（consumers / actions）负责把异常转成 {"ok": False, ...}。
"""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

DEFAULT_MODEL_ID = "wevision"

#: 9 个任务 id（对外契约，大小写不敏感，别名见 TASK_ALIASES）
TASKS = (
    "detection",
    "referring",
    "point",
    "count_box",
    "count_point",
    "ocr",
    "ocr_grounding",
    "segmentation",
    "matting",
)

#: 7 类任务族：给 README / Agent 列表用的分组
TASK_GROUPS = {
    "detection": ("detection",),
    "referring": ("referring",),
    "point": ("point",),
    "counting": ("count_box", "count_point"),
    "ocr": ("ocr", "ocr_grounding"),
    "segmentation": ("segmentation",),
    "matting": ("matting",),
}

#: 常见别名 -> 任务 id
TASK_ALIASES = {
    "det": "detection",
    "detect": "detection",
    "grounding": "referring",
    "ref": "referring",
    "seg": "segmentation",
    "segment": "segmentation",
    "mask": "segmentation",
    "count": "count_box",
    "counting": "count_box",
    "box_count": "count_box",
    "point_count": "count_point",
    "ocr_det": "ocr_grounding",
    "text": "ocr",
    "alpha": "matting",
    "cutout": "matting",
}

#: 需要必填参数的任务 -> 参数名
TASK_REQUIREMENTS = {
    "referring": ("query",),
    "ocr_grounding": ("query",),
}


class WeVisOneUnavailable(RuntimeError):
    """模型不可用（缺权重 / 缺推理库 / 未注册后端）。"""


def normalize_task(task: Any) -> str:
    """把外部传入的 task 归一化成 TASKS 里的 id；不认识就抛 ValueError。"""
    if isinstance(task, str):
        key = task.strip().lower().replace("-", "_").replace(" ", "_")
    else:
        key = ""
    if key in TASKS:
        return key
    alias = TASK_ALIASES.get(key)
    if alias in TASKS:
        return alias
    raise ValueError("未知任务 %r，可用任务：%s" % (task, ", ".join(TASKS)))


def _list_of(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return list(value)
    if isinstance(value, tuple):
        return list(value)
    if hasattr(value, "tolist"):  # numpy.ndarray
        data = value.tolist()
        return data if isinstance(data, list) else [data]
    return [value]


def _floats(value: Any) -> List[float]:
    out: List[float] = []
    for item in _list_of(value):
        try:
            out.append(float(item))
        except (TypeError, ValueError):
            continue
    return out


def _strs(value: Any) -> List[str]:
    return [str(item) for item in _list_of(value) if item is not None]


def _normalize_points(value: Any) -> List[Any]:
    """点集支持 [(x, y)] / [{"x": .., "y": ..}] / ndarray(N, 2)，统一成 [(x, y)]。"""
    out: List[Any] = []
    for item in _list_of(value):
        if isinstance(item, dict):
            if "x" in item and "y" in item:
                out.append((item["x"], item["y"]))
            else:
                out.append(item)
        elif isinstance(item, (list, tuple)):
            out.append(tuple(item))
        elif hasattr(item, "tolist"):
            inner = item.tolist()
            out.append(tuple(inner) if isinstance(inner, list) else inner)
        else:
            out.append(item)
    return out


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_result(task_id: str, raw: Any) -> Dict[str, Any]:
    """把后端原始输出归一化成统一结构（缺字段补空，绝不抛异常）。"""
    payload: Dict[str, Any] = raw if isinstance(raw, dict) else {}
    boxes = _list_of(payload.get("boxes"))
    scores = _floats(payload.get("scores"))
    labels = _strs(payload.get("labels"))
    points = _normalize_points(payload.get("points"))
    masks = _list_of(payload.get("masks"))
    texts = _strs(payload.get("texts"))

    if payload.get("count") is None:
        count = len(points) if task_id == "count_point" else len(boxes)
    else:
        count = _as_int(payload.get("count"), len(boxes))

    has_content = bool(boxes or points or masks or texts or labels)
    return {
        "status": "ok" if has_content else "empty",
        "task": task_id,
        "boxes": boxes,
        "scores": scores,
        "labels": labels,
        "points": points,
        "masks": masks,
        "texts": texts,
        "count": count,
        "raw": raw,
    }


def empty_result(task_id: str) -> Dict[str, Any]:
    """统一结构的空结果（dry_run / 预演用）。"""
    return normalize_result(task_id, None)


def resolve_weight_paths(model_id: str = DEFAULT_MODEL_ID) -> List[str]:
    """返回候选权重文件路径（可能存在也可能不存在），供 provider / service 判断。

    来源依次为：
    1. ModelFactory 注册表的 weight_path_key（core.json 的 model_paths.files）；
    2. 模型清单条目的 catalog.files（相对 resource_root 的 target/filename）；
    3. 环境变量 VISIONMIND_WEIGHTS_DIR 下的常见文件名。

    任何一环不可用都静默跳过——骨架里没有权重是常态。
    """
    paths: List[str] = []
    seen = set()

    def _add(value: Any) -> None:
        if not value:
            return
        text = str(value)
        if text not in seen:
            seen.add(text)
            paths.append(text)

    # 1) ModelFactory 的权重路径（逗号分隔的多 key 已展开）
    try:
        from core.backend.core import ModelFactory

        _add(ModelFactory._get_weight_path(model_id))
    except Exception:  # noqa: BLE001 - 骨架允许 core 未被完整初始化
        pass

    # 2) 模型清单 catalog.files
    try:
        from core.backend import model_catalog

        entry = model_catalog.get_model(model_id) or {}
        catalog = entry.get("catalog") or {}
        files = catalog.get("files") or []
        root = ""
        try:
            from core.common.app_paths import resource_root

            root = resource_root() or ""
        except Exception:  # noqa: BLE001
            root = ""
        for item in files:
            if not isinstance(item, dict):
                continue
            target = item.get("target") or item.get("filename") or ""
            if not target:
                continue
            candidate = target
            if root and not os.path.isabs(candidate):
                candidate = os.path.join(root, candidate)
            _add(candidate)
    except Exception:  # noqa: BLE001
        pass

    # 3) 环境变量兜底（与 path_resolver.get_weights_dir 对齐）
    try:
        weights_dir = os.environ.get("VISIONMIND_WEIGHTS_DIR") or ""
        if weights_dir:
            for name in ("wevision.pth", "wevision.pt", "wevision.safetensors"):
                _add(os.path.join(weights_dir, name))
    except Exception:  # noqa: BLE001
        pass

    return paths


def existing_weight_files(model_id: str = DEFAULT_MODEL_ID) -> List[str]:
    """候选路径里真实存在的文件（按首次出现去重）。"""
    out: List[str] = []
    seen = set()
    for path in resolve_weight_paths(model_id):
        for piece in str(path).split(","):
            piece = piece.strip()
            if not piece or piece in seen:
                continue
            seen.add(piece)
            try:
                if os.path.isfile(piece):
                    out.append(piece)
            except OSError:
                continue
    return out


#: 真实接入时由插件设置：factory(model_id, weight_files) -> 后端对象（需有 infer/run 方法）
_backend_factory: Optional[Callable[[str, List[str]], Any]] = None


def set_backend_factory(factory: Optional[Callable[[str, List[str]], Any]]) -> None:
    """注册真实推理后端工厂；传 None 恢复骨架（不可用）状态。"""
    global _backend_factory
    _backend_factory = factory


def get_backend_factory() -> Optional[Callable[[str, List[str]], Any]]:
    return _backend_factory


class WeVisOneService:
    """WeViSion 单例服务：lazy 探测后端 + 串行推理 + 统一结果结构。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._probe_lock = threading.Lock()
        self._backends: Dict[str, Any] = {}
        self._probed: Dict[str, bool] = {}
        self._executor: Optional[ThreadPoolExecutor] = None

    # ------------------------------------------------------------------ 探测
    def _probe(self, model_id: str) -> Any:
        """lazy 探测后端；None 表示不可用（结果缓存，不重复 import/加载）。"""
        with self._probe_lock:
            if model_id in self._probed:
                return self._backends.get(model_id)
            backend = None
            factory = _backend_factory
            if factory is not None:
                weight_files = existing_weight_files(model_id)
                try:
                    backend = factory(model_id, weight_files)
                except Exception as exc:  # noqa: BLE001 - 加载失败=不可用
                    print("[WeVisOne] 后端加载失败（%s）: %r" % (model_id, exc))
                    backend = None
            self._probed[model_id] = True
            if backend is not None:
                self._backends[model_id] = backend
            return backend

    def available(self, model_id: str = DEFAULT_MODEL_ID) -> bool:
        """模型是否可执行推理（骨架默认 False：没有权重、也没有注册后端）。"""
        return self._probe(model_id) is not None

    def unavailable_reason(self, model_id: str = DEFAULT_MODEL_ID) -> str:
        if self.available(model_id):
            return ""
        reasons: List[str] = []
        if not existing_weight_files(model_id):
            reasons.append("未找到权重文件")
        if _backend_factory is None:
            reasons.append("未注册真实推理后端")
        return "WeViSion 不可用（%s）" % "；".join(reasons or ["未知原因"])

    def reset(self, model_id: Optional[str] = None) -> None:
        """清缓存（权重替换后调用）。"""
        with self._lock:
            if model_id is None:
                self._backends.clear()
                self._probed.clear()
            else:
                self._backends.pop(model_id, None)
                self._probed.pop(model_id, None)

    # ------------------------------------------------------------------ 契约
    def run(
        self,
        model_id: str = DEFAULT_MODEL_ID,
        task: str = "detection",
        image: Any = None,
        query: Optional[str] = None,
        boxes: Any = None,
        points: Any = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """统一运行契约。

        Args:
            model_id: 模型 id（默认 wevision）。
            task: 任务 id（见 TASKS，支持别名，大小写不敏感）。
            image: 图片路径（str / os.PathLike）或已解码的 ndarray。
            query: 文本提示（referring / ocr_grounding 必填）。
            boxes: 参考框 [(x1, y1, x2, y2), ...]。
            points: 参考点 [(x, y), ...]。
            dry_run: True 时只校验参数并返回空结构，不探测后端。

        Returns:
            dict：{status, task, boxes, scores, labels, points, masks, texts, count, raw}

        Raises:
            WeVisOneUnavailable: 权重/推理库缺失，或未注册后端。
            ValueError: 任务 id 非法、image 缺失或缺少必填参数。
        """
        task_id = normalize_task(task)
        _check_inputs(task_id, image, query)
        if dry_run:
            return empty_result(task_id)
        with self._lock:
            backend = self._probe(model_id)
            if backend is None:
                raise WeVisOneUnavailable(self.unavailable_reason(model_id))
            infer = getattr(backend, "infer", None) or getattr(backend, "run", None)
            if not callable(infer):
                raise WeVisOneUnavailable(
                    "%s 的后端对象没有 infer()/run() 方法" % model_id
                )
            raw = infer(
                task=task_id,
                image=image,
                query=query,
                boxes=boxes,
                points=points,
            )
        return normalize_result(task_id, raw)

    def run_async(self, *args: Any, **kwargs: Any):
        """后台线程执行 run()，返回 concurrent.futures.Future。

        单线程池保证串行，适合界面里点一下就走的场景。
        """
        return self._executor_or_create().submit(self.run, *args, **kwargs)

    def _executor_or_create(self) -> ThreadPoolExecutor:
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="WeVisOne"
                )
            return self._executor

    def shutdown(self, wait: bool = False) -> None:
        with self._lock:
            executor, self._executor = self._executor, None
        if executor is not None:
            executor.shutdown(wait=wait)


def _check_inputs(task_id: str, image: Any, query: Optional[str]) -> None:
    if image is None:
        raise ValueError("WeViSion.run 缺少 image（路径或 ndarray）")
    if isinstance(image, str) and not image.strip():
        raise ValueError("WeViSion.run 的 image 路径为空")
    for name in TASK_REQUIREMENTS.get(task_id, ()):
        if name == "query" and not (query or "").strip():
            raise ValueError("任务 %s 需要 query（文本提示）" % task_id)


_SERVICE: Optional[WeVisOneService] = None
_SERVICE_LOCK = threading.Lock()


def get_wevisone_service() -> WeVisOneService:
    """全局单例（首次调用才创建，导入插件不产生副作用）。"""
    global _SERVICE
    if _SERVICE is None:
        with _SERVICE_LOCK:
            if _SERVICE is None:
                _SERVICE = WeVisOneService()
    return _SERVICE
