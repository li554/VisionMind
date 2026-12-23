# SPDX-License-Identifier: MIT
"""进程内存与显存占用采样：定位“模型越换越多、显存只涨不降”这类泄漏。

不依赖 torch 也能用：torch 缺失时显存字段为 None；psutil 缺失时 RSS 为 None。
采样很轻（一次 memory_info），可以放心在切换模型、切页、退出时调用。
"""

from __future__ import annotations

import os

_SELF_PID = os.getpid()


def _rss_mb():
    """当前进程常驻内存（MB），取不到返回 None。"""
    try:
        import psutil
        return round(psutil.Process(_SELF_PID).memory_info().rss / (1024 * 1024), 1)
    except Exception:  # noqa: BLE001
        return None


def _cuda_mb():
    """CUDA 显存占用（MB）：allocated 是张量实际占用，reserved 是缓存池。"""
    try:
        import torch
        if not torch.cuda.is_available():
            return None
        return {
            "allocated": round(torch.cuda.memory_allocated() / (1024 * 1024), 1),
            "reserved": round(torch.cuda.memory_reserved() / (1024 * 1024), 1),
        }
    except Exception:  # noqa: BLE001
        return None


def _model_counts():
    """模型共享表规模：条目数异常增长就是模型没被释放。"""
    try:
        from core.backend import model_runtime
        snap = model_runtime.snapshot()
        return {
            "runtime_entries": len(snap),
            "runtime_refs": sum(len(rec.get("refs") or {}) for rec in snap.values()),
        }
    except Exception:  # noqa: BLE001
        return {}


def snapshot() -> dict:
    """当前占用快照：rss_mb / cuda / 共享表规模。"""
    data = {"rss_mb": _rss_mb(), "cuda": _cuda_mb()}
    data.update(_model_counts())
    return data


def log_snapshot(tag: str = "resource") -> dict:
    """采样并写日志 + 面包屑（崩溃现场唯一可回溯的就是面包屑）。"""
    data = snapshot()
    try:
        import logging
        logging.getLogger("resource").info("%s %s", tag, data)
    except Exception:  # noqa: BLE001
        pass
    try:
        from core.common import breadcrumb
        breadcrumb.mark("resource.snapshot", tag=tag, rss=data.get("rss_mb"),
                        cuda=(data.get("cuda") or {}).get("allocated"),
                        models=data.get("runtime_entries"))
    except Exception:  # noqa: BLE001
        pass
    return data


def format_human(data: dict = None) -> str:
    """一行人类可读摘要（日志或状态栏用）。"""
    d = snapshot() if data is None else data
    parts = []
    if d.get("rss_mb") is not None:
        parts.append("内存 %.0fMB" % d["rss_mb"])
    cuda = d.get("cuda")
    if cuda:
        parts.append("显存 %.0f/%.0fMB" % (cuda.get("allocated") or 0,
                                       cuda.get("reserved") or 0))
    if d.get("runtime_entries") is not None:
        parts.append("模型条目 %s" % d["runtime_entries"])
    return " · ".join(parts) or "占用未知"