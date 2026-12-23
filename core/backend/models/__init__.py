# SPDX-License-Identifier: MIT
"""模型基础设施：接口基类与模型注册表。

所有具体模型实现（SAM / SAM2 / SAM ONNX / SAM3 / 细化 / YOLO 自训练）都已迁到
plugins/models_* 插件，本包不再直接依赖任何 *Wrapper 类。

类型与实例：注册表里的是"模型类型"（有 wrapper、roles、tasks、是否 requireWeights）；
用户为类型挂的具体权重是"模型实例"，见 core/backend/model_instances.py。
"""

from .base import ModelInterface, ModelOutput, coerce_model_outputs
from .registry import (
    get_registry,
    register_model,
    register_wrapper,
    unregister_owner,
)
def get_wrapper_class(name: str):
    """按型号名取 Wrapper 类（兼容旧接口，实际实现由模型插件注册）。"""
    entry = get_registry().get(name)
    return entry.get("wrapper_class") if entry else None


def get_all_wrapper_classes():
    """获取所有已注册的 Wrapper 类 {model_type: cls}。"""
    return {mt: e.get("wrapper_class") for mt, e in get_registry().items()}


__all__ = [
    'ModelInterface', 'ModelOutput', 'coerce_model_outputs',
    'register_model', 'register_wrapper',
    'unregister_owner', 'get_registry',
    'get_wrapper_class', 'get_all_wrapper_classes',
]
