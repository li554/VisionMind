# SPDX-License-Identifier: MIT
"""
推理参数默认值填充
从 core_settings 读取默认值，填充未指定的参数，消除各调用点的重复代码

模型的设置键由 core.view.model_roles 推导（`<role>_model` / `<role>_img_size`），
因此插件声明的新角色（text / understand / ...）无需在这里再写一遍键名。
"""
from typing import Any, Dict, Optional

from core.view import model_roles

#: 角色 → (默认模型, 默认图像尺寸)；未列出的角色用空模型 + 640
_ROLE_DEFAULTS = {
    "interactive": ("mobilesam_onnx", 1024),
    "example": ("sam3", 640),
    "refine": ("vitmatte", 896),
    "plain": ("", model_roles.DEFAULT_IMG_SIZE),
}


def _role_default(role: str):
    return _ROLE_DEFAULTS.get(str(role or ''), ("", model_roles.DEFAULT_IMG_SIZE))


def role_default_model(role: str) -> str:
    """角色默认模型型号：设置值（<role>_model）优先，其次内置默认，都没有则为空。

    推理入口不再把 "sam3" 之类型号名写进签名默认值——型号属于注册表/设置，
    这里只是它们的统一读取点。
    """
    from core.common.settings import settings
    builtin, _ = _role_default(role)
    key = model_roles.model_key(role)
    value = settings.get(key, builtin) if key else builtin
    return str(value or builtin or "")


def role_default_img_size(role: str) -> int:
    """角色默认推理尺寸（设置值优先，其次内置默认）。"""
    from core.common.settings import settings
    _, builtin = _role_default(role)
    key = model_roles.size_key(role)
    value = settings.get(key, builtin) if key else builtin
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(builtin)


def _resolve_refine_params() -> Dict[str, Any]:
    """从 core_settings 读取细化模型参数"""
    from core.common.settings import settings
    return {
        "refine_method": settings.get("refine_method", "vitmatte"),
        "use_onnx": settings.get("refine_use_onnx", True),
        "fast": settings.get("refine_fast", False),
        "L": settings.get("refine_image_size", 896),
        "trimap_thickness": settings.get("refine_trimap_thickness", 20),
        "use_roi": settings.get("refine_use_roi", True),
        "margin": settings.get("refine_roi_margin", 0.15),
    }


def resolve_role_params(
    role: str,
    model_type: str = None,
    img_size: int = None,
    smooth: bool = None,
    smooth_epsilon: float = None,
) -> Dict[str, Any]:
    """
    按模型角色填充「模型 + 输入尺寸 + 平滑」这组通用参数。

    设置键与设置页的模型卡片同源（model_roles.ROLE_MODEL_KEYS /
    ROLE_SIZE_KEYS），所以新增角色只要在插件里声明，这里与设置页都会自动
    覆盖，不用逐个加分支。

    Args:
        role: 模型角色 id（interactive / example / refine / plain / text / ...）
        model_type: 模型 id，None 则读 `<role>_model`
        img_size: 推理图像尺寸，None 则读 `<role>_img_size`
        smooth: 是否平滑，None 则读 mask_smooth_enabled
        smooth_epsilon: 平滑精度，None 则读 mask_smooth_epsilon

    Returns:
        含 model_type / img_size / smooth / smooth_epsilon 的字典
        （角色没有尺寸设置项时不带 img_size）
    """
    from core.common.settings import settings

    default_model, default_size = _role_default(role)
    params: Dict[str, Any] = {
        "model_type": model_type or settings.get(model_roles.model_key(role), default_model),
    }
    size_key = model_roles.size_key(role)
    if size_key:
        params["img_size"] = img_size or settings.get(size_key, default_size)
    elif img_size:
        params["img_size"] = img_size
    params["smooth"] = (smooth if smooth is not None
                        else settings.get("mask_smooth_enabled", True))
    params["smooth_epsilon"] = (smooth_epsilon if smooth_epsilon is not None
                                else settings.get("mask_smooth_epsilon", 0.001))
    return params


def resolve_example_params(
    model_type: str = None,
    refine: bool = None,
    smooth: bool = None,
    smooth_epsilon: float = None,
    img_size: int = None
) -> Dict[str, Any]:
    """
    填充自动标注推理参数的默认值（从 core_settings 读取）

    Args:
        model_type: 模型类型，None 则读 settings
        refine: 是否精细化，None 则读 settings
        smooth: 是否平滑，None 则读 settings
        smooth_epsilon: 平滑精度，None 则读 settings
        img_size: 推理图像尺寸，None 则读 settings

    Returns:
        参数字典，可直接 **kwargs 传给 example_predict
    """
    from core.common.settings import settings

    params = resolve_role_params("example", model_type=model_type, img_size=img_size,
                                 smooth=smooth, smooth_epsilon=smooth_epsilon)
    params["refine"] = (refine if refine is not None
                        else settings.get("high_precision", True))
    params.update(_resolve_refine_params())
    return params


def resolve_interactive_params(
    model_type: str = None,
    refine: bool = None,
    smooth: bool = None,
    smooth_epsilon: float = None,
    img_size: int = None
) -> Dict[str, Any]:
    """
    填充交互式推理参数的默认值（从 core_settings 读取）

    Args:
        同 resolve_example_params

    Returns:
        参数字典
    """
    from core.common.settings import settings

    params = resolve_role_params("interactive", model_type=model_type, img_size=img_size,
                                 smooth=smooth, smooth_epsilon=smooth_epsilon)
    params["refine"] = (refine if refine is not None
                        else settings.get("high_precision", True))
    params.update(_resolve_refine_params())
    return params


def resolve_plain_params(model_type: str = None, img_size: int = None) -> Dict[str, Any]:
    """
    填充普通模型（plain 角色，无需提示）推理参数的默认值

    Args:
        model_type: 模型类型，None 则读 settings 里的 plain_model
        img_size: 推理图像尺寸，None 则读 settings 里的 plain_img_size

    Returns:
        参数字典，可直接 **kwargs 传给 unified_inference
    """
    params = resolve_role_params("plain", model_type=model_type, img_size=img_size)
    return {
        "model_type": params["model_type"],
        "img_size": params.get("img_size", model_roles.DEFAULT_IMG_SIZE),
        "smooth": params["smooth"],
        "smooth_epsilon": params["smooth_epsilon"],
    }

