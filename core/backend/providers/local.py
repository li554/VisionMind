# SPDX-License-Identifier: AGPL-3.0-or-later
"""本地推理 provider（packaging-plan.md P6）

直接委托 core.backend.unified_inference（原实现），行为零变化：
torch / ONNX 栈均来自本机，这是默认且始终可用的推理来源。
"""
from .base import InferenceProvider


class LocalProvider(InferenceProvider):
    """本地 provider：薄封装，不做任何预处理与结果改写。"""

    name = "local"

    def available(self) -> tuple:
        return True, ""

    def unified_inference(self, **kwargs) -> list:
        # 惰性导入：providers 包被 import 时不拉起 torch/cv2 重依赖链
        from core.backend.unified_inference import unified_inference as _impl
        return _impl(**kwargs)
