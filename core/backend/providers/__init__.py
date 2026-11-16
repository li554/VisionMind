# SPDX-License-Identifier: AGPL-3.0-or-later
"""推理 provider 抽象包（packaging-plan.md P6）

- base：InferenceProvider 接口 + ProviderError（带错误码）
- local：本地实现（委托原 unified_inference，零行为变化）
- remote：云端 HTTP 实现（自建推理服务）
- adapter：本地数据结构 <-> 远端 JSON 协议
- router：同签名路由入口（文本/示例可走云端，模型/交互恒本地）

对外主入口：core.backend.providers.unified_inference（= router 实现）。
"""
from .base import InferenceProvider, ProviderError
from .router import route_decision, unified_inference

__all__ = [
    "InferenceProvider",
    "ProviderError",
    "route_decision",
    "unified_inference",
]
