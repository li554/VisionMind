# SPDX-License-Identifier: MIT
"""配置文件读写可靠性辅助。

统一做两件事：
1. 原子写：同目录临时文件 + flush + fsync + ``os.replace``，写失败/中断时原文件不变；
2. 损坏备份：解析失败时把原文件原样复制到 ``<path>.corrupt-<timestamp>``，
   原文件保持不动，供调用方在上层停止自动回写/给 UI 展示可读错误。
"""
import json
import os
import time

from .atomic_io import atomic_write_bytes, atomic_write_text


def backup_corrupt_file(path: str) -> str:
    """把损坏的配置文件原样复制为 ``<path>.corrupt-<timestamp>``。

    原文件保持不变（不移动、不覆盖）。返回备份路径；备份失败返回空串
    （原因打到控制台，调用方仍应保留原文件且不自动覆盖）。
    """
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as exc:
        print(f"[config_io] 读取损坏配置失败，无法生成备份 {path}: {exc}")
        return ""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base = f"{path}.corrupt-{stamp}"
    candidate = base
    index = 2
    while os.path.exists(candidate):
        candidate = f"{base}-{index}"
        index += 1
    try:
        atomic_write_bytes(candidate, data, fsync=True)
    except OSError as exc:
        print(f"[config_io] 写入损坏配置备份失败 {candidate}: {exc}")
        return ""
    return candidate


def atomic_write_json(path: str, obj, indent: int = 2, ensure_ascii: bool = False) -> None:
    """原子写入 JSON（临时文件 + fsync + os.replace）。失败抛异常且不破坏原文件。"""
    text = json.dumps(obj, indent=indent, ensure_ascii=ensure_ascii)
    atomic_write_text(path, text, fsync=True)


def atomic_copy_file(src: str, dst: str) -> None:
    """原子复制文件内容（先完整写入同目录临时文件，再替换目标）。"""
    with open(src, "rb") as handle:
        data = handle.read()
    atomic_write_bytes(dst, data, fsync=True)


__all__ = ["backup_corrupt_file", "atomic_write_json", "atomic_copy_file"]
