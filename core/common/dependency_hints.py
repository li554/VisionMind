# SPDX-License-Identifier: MIT
"""可选依赖识别与安装提示。

项目里有几处「可选依赖」：低光照增强的 libllie、WeVisOne-VL 推理包、模型运行时
的 torch / onnxruntime / segment-anything / sam2 / sam3 等。缺这些包时功能不可用，但错误通常只是一条
``ModuleNotFoundError`` 进了控制台，用户看不到、也不知道装什么。

本模块只做两件事：

1. 从异常/日志文本里认出缺的是哪个模块（:func:`missing_module`）；
2. 给出中文功能名与安装命令，供界面弹提示条（InfoBar）使用（:func:`format_missing`）。

刻意不 import 任何第三方依赖、也不依赖 Qt，方便单元测试与后台线程调用。
"""

from __future__ import annotations

import re
from typing import Optional, Tuple

# 已知可选依赖：label 用于标题，feature 说明缺了它哪个功能不可用。
# install 是给用户复制执行的安装命令；未列出的模块按 pip 包名兜底。
OPTIONAL_DEPENDENCIES = {
    "libllie": {
        "label": "libllie",
        "feature": "增强图显示（低光照增强）",
        "install": "pip install libllie",
    },
    "wevisone_vl": {
        "label": "WeVisOne-VL 推理包",
        "feature": "WeVisOne-VL 模型推理",
        "install": "pip install -e <WeVisOne-VL 仓库路径>",
    },
    "torch": {
        "label": "PyTorch",
        "feature": "深度学习模型推理",
        "install": "pip install torch",
    },
    "onnxruntime": {
        "label": "ONNX Runtime",
        "feature": "ONNX 模型推理",
        "install": "pip install onnxruntime",
    },
    "onnxruntime-gpu": {
        "label": "ONNX Runtime GPU",
        "feature": "ONNX GPU 模型推理",
        "install": "pip install onnxruntime-gpu",
    },
    "segment_anything": {
        "label": "官方 SAM",
        "feature": "SAM 交互式分割",
        "install": "pip install git+https://github.com/facebookresearch/segment-anything.git",
    },
    "sam2": {
        "label": "官方 SAM 2",
        "feature": "SAM 2 交互式分割",
        "install": "pip install git+https://github.com/facebookresearch/sam2.git",
    },
    "sam3": {
        "label": "官方 SAM 3",
        "feature": "SAM 3 文本 / 框提示分割（适用 SAM License）",
        "install": "pip install git+https://github.com/facebookresearch/sam3.git",
    },
    "paddle": {
        "label": "PaddlePaddle",
        "feature": "Paddle 模型推理",
        "install": "pip install paddlepaddle",
    },
    "paddleocr": {
        "label": "PaddleOCR",
        "feature": "OCR 模型推理",
        "install": "pip install paddleocr",
    },
    "cv2": {
        "label": "OpenCV",
        "feature": "图像处理",
        "install": "pip install opencv-python",
    },
}

# import 名 -> 规范化键（安装命令按规范化后的包名理解）
_ALIASES = {
    "opencv-python": "cv2",
    "opencv-contrib-python": "cv2",
    "onnxruntime_gpu": "onnxruntime-gpu",
}

_MODULE_PATTERNS = (
    re.compile(r"No module named ['\"]([\w.\-]+)['\"]"),
    re.compile(r"缺少 Python 包[:：]\s*([\w.\-]+)"),
    re.compile(r"ModuleNotFoundError[^\n]*?['\"]([\w.\-]+)['\"]"),
    re.compile(r"未安装可选依赖\s+([A-Za-z][\w.\-]*)"),
)

# 长名优先，避免 "onnxruntime" 抢先匹配 "onnxruntime-gpu" 前半段
_KNOWN_NAMES = sorted(OPTIONAL_DEPENDENCIES, key=len, reverse=True)


def _normalize(name: str) -> str:
    """把模块名归一化成依赖表里的键（保持用户可读的包名）。"""
    n = (name or "").strip()
    if not n:
        return ""
    return _ALIASES.get(n, n)


def missing_module(text) -> Optional[str]:
    """从错误文本里认出缺失的模块名；认不出返回 None。

    先按已知依赖名做整词匹配（命中率高、不会把 "torch" 匹配进 "torchvision" 之外的
    误伤），再退回通用正则提取 ``No module named 'x'`` 这类文本。
    """
    if not text:
        return None
    s = str(text)
    for name in _KNOWN_NAMES:
        if re.search(r"(?<![\w.\-])" + re.escape(name) + r"(?![\w\-])", s):
            return _normalize(name)
    for pattern in _MODULE_PATTERNS:
        match = pattern.search(s)
        if match:
            return _normalize(match.group(1))
    return None


def is_dependency_error(text) -> bool:
    """文本是否像「缺依赖」而不是普通业务错误。"""
    return missing_module(text) is not None


def format_missing(module: str) -> Tuple[str, str]:
    """把缺的模块格式化成提示条标题与正文（含安装命令）。"""
    key = _normalize(module)
    # 插件包缺失（No module named 'plugins.models_xxx'）不是 pip 依赖，提示去启用/检查插件，
    # 别让用户去 pip install 一个 pip 上不存在的名字。
    if key.startswith("plugins."):
        return (
            "缺少插件：%s" % key,
            "该功能对应的插件包未启用或未加载：%s\n"
            "请检查 plugins/ 目录与该插件声明的依赖，或改用其它已启用的模型。" % key,
        )
    info = OPTIONAL_DEPENDENCIES.get(key)
    if info is None:
        name = module or key or "未知模块"
        return (
            "缺少依赖：%s" % name,
            "需要安装可选的 Python 包 %s。\n\n安装命令：pip install %s\n"
            "未安装时该功能不可用，不影响其它功能。" % (name, key or name),
        )
    return (
        "缺少依赖：%s" % info["label"],
        "功能「%s」需要可选依赖 %s，当前环境未安装。\n\n安装命令：%s\n"
        "未安装时该功能不可用，不影响其它功能。"
        % (info["feature"], info["label"], info["install"]),
    )


__all__ = [
    "OPTIONAL_DEPENDENCIES",
    "format_missing",
    "is_dependency_error",
    "missing_module",
]
