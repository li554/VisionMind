# SPDX-License-Identifier: MIT
"""轻量面包屑：把「用户最后做了什么」实时落盘。

为什么需要：faulthandler 只能在崩溃那一刻写下**当前**的 Python 栈。
如果崩溃发生在原生层（Qt/图形驱动）、或者栈顶停在事件循环里，从栈里
看不出用户崩之前是在切页面、切模型还是点右键。面包屑补上这段上下文。

代价控制：
- 每条一行，写完即 flush —— 进程被强杀时最后一行也不会丢；
- 超过 512KB 轮转成 breadcrumb.log.1，只保留一份旧文件；
- 内存里只留最近 40 条，供崩溃提示与测试读取。
"""
from __future__ import annotations

import os
import threading
from collections import deque
from datetime import datetime

_MAX_BYTES = 512 * 1024
_RING_SIZE = 40

_lock = threading.Lock()
_ring: deque[str] = deque(maxlen=_RING_SIZE)
_path_cache: str | None = None
_enabled = True


def _path() -> str:
    global _path_cache
    if _path_cache is None:
        from .app_paths import logs_dir
        base = logs_dir()
        os.makedirs(base, exist_ok=True)
        _path_cache = os.path.join(base, "breadcrumb.log")
    return _path_cache


def _rotate_if_needed(path: str) -> None:
    try:
        if os.path.exists(path) and os.path.getsize(path) > _MAX_BYTES:
            backup = path + ".1"
            try:
                os.remove(backup)
            except OSError:
                pass
            os.replace(path, backup)
    except OSError:
        pass


def _format(step: str, ctx: dict) -> str:
    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    parts = [f"{ts} {step}"]
    for key, value in ctx.items():
        text = str(value).replace("\n", " ")
        if len(text) > 120:
            text = text[:117] + "..."
        parts.append(f"{key}={text}")
    return " ".join(parts)


def mark(step: str, **ctx) -> None:
    """记录一步操作。永不抛异常（诊断设施不能影响业务）。"""
    if not _enabled:
        return
    line = _format(step, ctx)
    with _lock:
        _ring.append(line)
    try:
        path = _path()
        _rotate_if_needed(path)
        with open(path, "a", encoding="utf-8", errors="replace") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def snapshot_last(n: int = _RING_SIZE) -> list[str]:
    """最近 n 步（内存副本，不读磁盘）。"""
    with _lock:
        items = list(_ring)
    return items[-n:]


def tail_text(n: int = 5) -> str:
    """最近 n 步拼成多行文本，供崩溃提示弹窗使用。"""
    return "\n".join(snapshot_last(n))


def clear() -> None:
    """清空内存环并删除文件（测试用）。"""
    with _lock:
        _ring.clear()
    try:
        path = _path()
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def disable() -> None:
    """临时关闭记录（压力测试里避免写盘干扰）。"""
    global _enabled
    _enabled = False


def enable() -> None:
    global _enabled
    _enabled = True
