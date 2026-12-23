# SPDX-License-Identifier: MIT
"""模型对象共享表：同一 model_id + 同一 purpose 只构造一次真实模型。

背景：一个模型可能被多个消费方同时使用（示例推理器的 BaseSegmentor 缓存、
标注消费点的适配器、Agent action）。各自 ModelFactory.create 一次会重复加载
权重、各占一份显存。这里用引用计数保证同一 (model_id, purpose) 只有一份对象，
purpose 用完后按 purpose 整体释放账本；模型对象的 .release() 仍由持有方调用
（本模块不负责释放显存，只负责账本与串行推理锁）。
"""

from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, Optional


class ModelRuntime:
    """模型对象共享表 + 同模型串行推理锁。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        #: model_id -> {"model": obj, "refs": {purpose: count}, "created_at": ts}
        self._models: Dict[str, Dict[str, Any]] = {}
        #: model_id -> threading.Lock（同 id 串行推理）
        self._infer_locks: Dict[str, threading.Lock] = {}

    # ---- 对象共享 ----------------------------------------------------
    def acquire(self, model_id: str, purpose: str = "default",
                factory: Optional[Callable[[], Any]] = None):
        """取（必要时创建）model_id 的共享对象，并登记一次 purpose 引用。

        返回对象或 None。factory 抛异常时返回 None（只打印，不向上抛）。
        """
        mid = (model_id or "").strip()
        if not mid:
            return None
        use = purpose or "default"
        with self._lock:
            rec = self._models.get(mid)
            if rec is not None and rec.get("model") is not None:
                rec["refs"][use] = int(rec["refs"].get(use, 0)) + 1
                return rec["model"]

            model = None
            if factory is not None:
                try:
                    model = factory()
                except Exception as exc:  # noqa: BLE001
                    print(f"[ModelRuntime] 创建模型 {mid} 失败: {exc}")
                    return None
            if model is None:
                return None
            self._models[mid] = {
                "model": model,
                "refs": {use: 1},
                "created_at": time.time(),
            }
            return model

    def bind_model(self, model_id: str, model: Any, purpose: str = "default") -> bool:
        """把已构造的对象登记进共享表（外部已创建时用，避免再 create 一次）。"""
        mid = (model_id or "").strip()
        if not mid or model is None:
            return False
        with self._lock:
            rec = self._models.get(mid)
            if rec is not None and rec.get("model") is not None and rec["model"] is not model:
                return False
            if rec is None:
                self._models[mid] = {"model": model, "refs": {purpose or "default": 1},
                                     "created_at": time.time()}
                return True
            rec["refs"][purpose or "default"] = int(rec["refs"].get(purpose or "default", 0)) + 1
            return True

    def get(self, model_id: str):
        with self._lock:
            rec = self._models.get((model_id or "").strip())
            return rec.get("model") if rec else None

    def release(self, model_id: str, purpose: Optional[str] = None) -> int:
        """释放账本引用（purpose=None 清空该模型全部引用）。返回剩余引用数。

        注意：这是账本操作，不调用 model.release()，不删除对象——
        真正的显存释放由持有方负责；trim() 才把空条目移出共享表。
        """
        mid = (model_id or "").strip()
        with self._lock:
            rec = self._models.get(mid)
            if rec is None:
                return 0
            if purpose is None:
                rec["refs"].clear()
            else:
                rec["refs"].pop(purpose, None)
            return sum(rec["refs"].values())

    def release_all(self, purpose: Optional[str] = None) -> int:
        with self._lock:
            n = 0
            for rec in self._models.values():
                if purpose is None:
                    rec["refs"].clear()
                else:
                    rec["refs"].pop(purpose, None)
                n += 1
            return n

    def trim(self) -> int:
        """移出引用为空的条目，返回移除数量。"""
        with self._lock:
            empty = [mid for mid, rec in self._models.items() if not rec["refs"]]
            for mid in empty:
                self._models.pop(mid, None)
                self._infer_locks.pop(mid, None)
            return len(empty)

    def snapshot(self) -> Dict[str, dict]:
        with self._lock:
            return {
                mid: {
                    "refs": dict(rec["refs"]),
                    "purpose_count": len(rec["refs"]),
                    "created_at": rec["created_at"],
                }
                for mid, rec in self._models.items()
            }

    def reset(self) -> None:
        """清空共享表（测试与卸载插件时用，不调用 release）。"""
        with self._lock:
            self._models.clear()
            self._infer_locks.clear()

    # ---- 推理串行 ----------------------------------------------------
    @contextmanager
    def inference_lock(self, model_id: str):
        """同一 model_id 串行推理；不同 model_id 互不阻塞。"""
        mid = (model_id or "").strip() or "__default__"
        with self._lock:
            lock = self._infer_locks.setdefault(mid, threading.Lock())
        with lock:
            yield


#: 全局共享表（进程内唯一）
runtime = ModelRuntime()


def acquire(model_id: str, purpose: str = "default", factory: Optional[Callable[[], Any]] = None):
    return runtime.acquire(model_id, purpose, factory)


def bind_model(model_id: str, model: Any, purpose: str = "default") -> bool:
    return runtime.bind_model(model_id, model, purpose)


def release(model_id: str, purpose: Optional[str] = None) -> int:
    return runtime.release(model_id, purpose)


def trim() -> int:
    return runtime.trim()


def snapshot() -> Dict[str, dict]:
    return runtime.snapshot()
