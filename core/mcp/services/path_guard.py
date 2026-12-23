# SPDX-License-Identifier: MIT
"""MCP 文件访问边界校验：拒绝 .. 穿越、项目外路径与符号链接逃逸。"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Union

PathLike = Union[str, "os.PathLike[str]"]


class PathGuardError(ValueError):
    """请求的文件路径越出了允许目录或包含 .. 穿越片段。"""


def _real(path: PathLike) -> str:
    return os.path.normcase(os.path.realpath(os.fspath(path)))


def has_parent_reference(text: str) -> bool:
    return any(part == ".." for part in re.split(r"[\\/]+", str(text or "")))


def reject_parent_reference(text: str, what: str = "路径") -> None:
    if has_parent_reference(text):
        raise PathGuardError(f"{what}不允许包含 .. 穿越")


def is_within(base: PathLike, target: PathLike) -> bool:
    """判断 target 的真实路径（解开符号链接后）是否位于 base 内。"""
    base_real = _real(base)
    target_real = _real(target)
    try:
        return os.path.commonpath([base_real, target_real]) == base_real
    except ValueError:
        return False


def ensure_within(base: PathLike, target: PathLike, what: str = "路径") -> Path:
    """返回 target 的规范路径；不在 base 内时抛出 PathGuardError。"""
    resolved = Path(os.path.realpath(os.fspath(target)))
    if not is_within(base, resolved):
        raise PathGuardError(f"{what}越界：必须位于允许目录内")
    return resolved
