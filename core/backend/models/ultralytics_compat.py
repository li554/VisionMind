# SPDX-License-Identifier: AGPL-3.0-or-later
"""第三方依赖兼容补丁（只修正调用签名差异，不改依赖源码本体）。

ultralytics 8.4.x 的 SAM3 解码器在「框/示例提示 + 特征图尺寸与缓存不一致」时，
会以 3 个参数调用 `TransformerDecoder._get_coords(H, W, device)`，
而该方法实际签名为 `_get_coords(H, W, device, dtype)`，导致：

    TypeError: TransformerDecoder._get_coords() missing 1 required positional argument: 'dtype'

这里把 `_get_coords` 包装为实例方法，仅补齐缺失的 dtype（取模块参数精度，
与内部 `reference_boxes.dtype` 一致），坐标计算逻辑与数值结果完全不变。

补丁由桌面端（SAM3Wrapper.load）与服务端（ModelManager 加载后端）共同触发，
并且幂等；环境中没有 ultralytics 时静默返回 False，不影响启动。
"""
from __future__ import annotations

# 幂等标记：挂到被替换的函数上，避免重复包装
_PATCH_FLAG = "_visionmind_patched"


def apply_ultralytics_sam3_compat() -> bool:
    """应用 SAM3 解码器兼容补丁。

    Returns:
        True 表示本次成功打了补丁；False 表示无需/无法补丁（缺依赖、已补过）。
    """
    try:
        from ultralytics.models.sam.sam3.decoder import TransformerDecoder
    except Exception:
        return False

    orig = getattr(TransformerDecoder, "_get_coords", None)
    if orig is None or getattr(orig, _PATCH_FLAG, False):
        return False
    try:
        import torch
    except Exception:
        return False

    def _get_coords(self, H, W, device, dtype=None):
        if dtype is None:
            try:
                dtype = next(self.parameters()).dtype
            except StopIteration:
                dtype = torch.float32
        return orig(H, W, device, dtype)

    setattr(_get_coords, _PATCH_FLAG, True)
    # 不使用 staticmethod 包装：需要 self 才能推断出模型的参数精度
    TransformerDecoder._get_coords = _get_coords
    return True
