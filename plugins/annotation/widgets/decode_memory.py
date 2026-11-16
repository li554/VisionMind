# SPDX-License-Identifier: AGPL-3.0-or-later
"""解码内存预算 — 把"大图整帧解码"串行化，避免并发解码把 RSS 顶爆。

背景（0xC0000409 闪退的成因链）:

Qt 的 QImageReader 对 JPEG 支持按 DCT 比例解码（setScaledSize 真的只分配目标
尺寸），但 **PNG / BMP / TIFF 等格式的 handler 仍会先分配整帧**，然后才缩放。实测
8000x6000（48M px）的 PNG 用 setScaledSize(88, 88) 读缩略图，耗时 0.15s（与直接
读原图同量级，约 192 MiB 整帧分配）；再叠加画布解码池（3 并发）与缩略图池
（8 并发），一次"连续切换超大图"就能同时申请 1.5–2 GiB。分配失败时 Qt/C++ 抛
std::bad_alloc → std::terminate → abort() → 进程以 0xC0000409 直接消失，
Python 层连 traceback 都来不及写（本仓库 25+ 次崩溃都是这个签名）。

因此这里提供一个**进程级**的大图解码闸门：估计整帧字节数超过阈值的解码任务，
必须排队拿锁、一次只跑一个。并发度从 "3 张画布 + 8 张缩略图" 降到 1，
峰值内存从 N × 帧大小降到 1 × 帧大小；小图（绝大多数）完全不受影响。

用法::

    from .decode_memory import (
        acquire_big_frame_slot, release_big_frame_slot, is_big_frame,
    )

    big = is_big_frame(width, height)
    if big and not acquire_big_frame_slot(is_stale=lambda: not self._is_current()):
        return                          # 排队期间已过期，放弃
    try:
        image = reader.read()
    finally:
        if big:
            release_big_frame_slot()
"""
import threading

# 单帧估计内存 >= 64 MiB（约 1600 万像素 RGB32）即视为"大图"。
# 取值取舍：再小会把常见的 4000x3000(12M px, 48 MiB) 也串行化，缩略图明显变慢；
# 再大则 3 并发 PNG 解码仍有 ~500 MiB 峰值，余量不足。
BIG_FRAME_BYTES = 64 * 1024 * 1024

# Qt 默认的图像分配上限（QImageIOHandler 的 256 MB）。超过它的整帧分配会被
# Qt 直接拒绝（返回 null 图 + 一条 qt.gui.imageio 警告），不会 abort。
QT_ALLOCATION_LIMIT_BYTES = 256 * 1024 * 1024

_lock = threading.Lock()

# 排队等锁的轮询粒度：既要能及时观察到"代次已过期"，又不至于忙等。
_POLL_SECONDS = 0.02
# 等锁上限：单个大图解码实测 0.15–1.5s，30s 足够覆盖极慢的机械盘/网络盘；
# 超时说明有任务异常卡死，此时宁可直接放弃这张图，也不要把线程池堵死。
_ACQUIRE_TIMEOUT_SECONDS = 30.0


def estimate_frame_bytes(width: int, height: int, bytes_per_pixel: int = 4) -> int:
    """估计整帧解码需要的内存（RGB32 / ARGB32 都是 4 字节/像素）。"""
    if width <= 0 or height <= 0:
        return 0
    return int(width) * int(height) * int(bytes_per_pixel)


def is_big_frame(width: int, height: int, bytes_per_pixel: int = 4) -> bool:
    """该尺寸的整帧分配是否算"大图"（需要走串行闸门）。"""
    return estimate_frame_bytes(width, height, bytes_per_pixel) >= BIG_FRAME_BYTES


def exceeds_qt_limit(width: int, height: int, bytes_per_pixel: int = 4) -> bool:
    """整帧是否超过 Qt 的分配上限（Qt 会直接拒绝，需要走 PIL 回退）。"""
    return estimate_frame_bytes(width, height, bytes_per_pixel) >= QT_ALLOCATION_LIMIT_BYTES


def acquire_big_frame_slot(is_stale=None, timeout: float = _ACQUIRE_TIMEOUT_SECONDS) -> bool:
    """申请大图解码槽位；排队期间若已过期则放弃。

    Args:
        is_stale: 可选 callable() -> bool，返回 True 表示该请求已作废
            （快速切图时旧代次全部作废），此时立即返回 False 不再等锁。
        timeout: 最长等锁秒数。

    Returns:
        True 表示已拿到槽位，调用方必须在 finally 里 release_big_frame_slot()。
    """
    waited = 0.0
    while True:
        if is_stale is not None and is_stale():
            return False
        if _lock.acquire(timeout=_POLL_SECONDS):
            # 拿到锁之后再确认一次：排队期间用户很可能已经切走
            if is_stale is not None and is_stale():
                _lock.release()
                return False
            return True
        waited += _POLL_SECONDS
        if waited >= timeout:
            return False


def release_big_frame_slot() -> None:
    """释放大图解码槽位（与 acquire 成对，必须在 finally 里调用）。"""
    try:
        _lock.release()
    except RuntimeError:
        # 未持有锁（重复释放 / 逻辑错误）：不抛，避免把解码线程带崩
        pass


def available_physical_bytes() -> int:
    """当前可用物理内存（字节）；取不到时返回 0（视为未知，不阻止解码）。"""
    try:
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return int(st.ullAvailPhys)
    except Exception:
        pass
    return 0


def has_room_for(num_bytes: int, reserve_bytes: int = 768 * 1024 * 1024) -> bool:
    """可用内存是否够再分配 num_bytes（并留出 reserve_bytes 余量）。

    用于"超大图回退解码"这类一次性 300 MiB–1 GiB 的分配：宁可提示用户
    "内存不足，已跳过解码"，也不要在分配失败时被 std::bad_alloc 带崩进程
    （abort 是进程级强杀，Python 拦不住）。取不到总内存时保守返回 True，
    避免在非 Windows/受限环境里把功能直接关死。
    """
    available = available_physical_bytes()
    if available <= 0:
        return True
    return available >= int(num_bytes) + int(reserve_bytes)


def human_mib(num_bytes: int) -> str:
    """把字节数格式化成 MiB 字符串（错误提示用）。"""
    return f"{num_bytes / (1024 * 1024):.0f} MiB"
