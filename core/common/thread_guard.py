# SPDX-License-Identifier: MIT
"""QThread 生命周期护栏：绝不让运行中的线程失去引用。

为什么需要它（2026-11-28 的闪退）：`QThread` 是线程的句柄而非线程本身。
Python 侧把唯一引用置空后，GC 会析构这个句柄；若此时线程还在跑，Qt 在
Windows 上会直接 fail-fast（`QThread: Destroyed while thread '' is still
running` → 0xC0000409），或者更隐蔽地在主线程 GC 时踩坏堆（0xC0000374）。
这类崩溃**没有 Python 异常**，excepthook 抓不到，用户看到的就是"毫无提示地闪退"。

因此本模块强制两条纪律：

1. 从 ``start()`` 到线程真正结束，始终有强引用（``track`` 负责）。
2. 只有 ``wait()`` 确认退出后才允许丢引用；``wait`` 超时就继续持有，让进程
   退出时由 Qt 自己收尾（进程结束不跑 Python GC，不会踩析构）。

用法::

    keeper = default_keeper()
    thread = keeper.track(QThread(self))
    thread.start()
    ...
    if not keeper.retire(thread, 5000):
        breadcrumb.mark("thread.stale", name=thread.objectName())
"""
from __future__ import annotations

import time
from typing import Dict, Optional

from PySide6.QtCore import QObject, QThread


class ThreadKeeper(QObject):
    """持有 QThread 的强引用，并在安全时机释放。"""

    def __init__(self, name: str = "threads", parent=None):
        super().__init__(parent)
        self._label = str(name)
        self._tracked: Dict[int, QThread] = {}

    # ---- 跟踪 ----
    def track(self, thread: Optional[QThread]) -> Optional[QThread]:
        """登记一个线程，返回它本身（便于链式写法）。"""
        if thread is None:
            return thread
        self._tracked[id(thread)] = thread
        # 线程自然结束时自动摘除：此时句柄已安全，不会再有析构交错
        thread.finished.connect(lambda t=thread: self._forget(t))
        return thread

    def _forget(self, thread) -> None:
        try:
            self._tracked.pop(id(thread), None)
        except Exception:  # noqa: BLE001 - 清理路径不能抛
            pass

    def untrack(self, thread) -> None:
        """显式放弃跟踪（仅当确认线程已结束）。"""
        self._forget(thread)

    # ---- 回收 ----
    def retire(self, thread: Optional[QThread], timeout_ms: int = 5000) -> bool:
        """请求退出并等待；返回 True 表示引用已可安全丢弃。"""
        if thread is None:
            return True
        try:
            if thread.isRunning():
                thread.quit()
                ok = bool(thread.wait(int(timeout_ms)))
            else:
                ok = True
        except RuntimeError:
            # 底层 C++ 对象已销毁（理论上不该发生）：摘引用即可
            self._forget(thread)
            return True
        if ok:
            self._forget(thread)
        else:
            # 关键：**不摘引用**。让它继续被持有到进程结束。
            self._tracked[id(thread)] = thread
            self._note_stale(thread, timeout_ms)
        return ok

    def _note_stale(self, thread, timeout_ms: int) -> None:
        try:
            name = thread.objectName() or ""
        except RuntimeError:
            name = "<destroyed>"
        print("[ThreadKeeper:%s] 线程 %r 在 %dms 内未退出，保留引用直到进程结束"
              % (self._label, name, timeout_ms))
        try:
            from core.common import breadcrumb
            breadcrumb.mark("thread.stale", keeper=self._label,
                            thread=name, timeout_ms=timeout_ms)
        except Exception:  # noqa: BLE001 - 取证失败不影响主流程
            pass

    def drain_all(self, timeout_ms: int = 5000) -> bool:
        """逐个回收；返回是否全部按时退出。"""
        deadline = time.perf_counter() + max(0, int(timeout_ms)) / 1000.0
        ok_all = True
        for thread in list(self._tracked.values()):
            remaining = int((deadline - time.perf_counter()) * 1000.0)
            if remaining <= 0:
                ok_all = False
                continue
            if not self.retire(thread, remaining):
                ok_all = False
        return ok_all

    # ---- 观测（测试用）----
    def count(self) -> int:
        return len(self._tracked)

    def alive(self) -> int:
        """仍在运行的被跟踪线程数。"""
        n = 0
        for thread in list(self._tracked.values()):
            try:
                if thread.isRunning():
                    n += 1
            except RuntimeError:
                pass
        return n


_DEFAULT: Optional[ThreadKeeper] = None


def default_keeper() -> ThreadKeeper:
    """进程级共享 keeper（延迟创建：import 时可能还没有 QApplication）。"""
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = ThreadKeeper("global")
    return _DEFAULT


__all__ = ["ThreadKeeper", "default_keeper"]