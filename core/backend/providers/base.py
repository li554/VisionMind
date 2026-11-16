# SPDX-License-Identifier: AGPL-3.0-or-later
"""推理 provider 抽象（packaging-plan.md P6）

- InferenceProvider：本地 / 云端推理的统一接口，方法契约与
  core.backend.unified_inference.unified_inference 完全一致（同名同参）；
- ProviderError：带错误码的 provider 异常，错误码原样出现在上层
  run_inference 的 status=error message 中（§7「给错误码」）。

错误码约定：
- CLOUD_NOT_CONFIGURED   未配置 endpoint（云端·需连接）
- CLOUD_UNREACHABLE      连接失败 / 网络不可达
- CLOUD_TIMEOUT          请求超时
- CLOUD_AUTH             鉴权失败（401 / 403）
- CLOUD_HTTP_<code>      其他非 2xx 响应
- CLOUD_BAD_RESPONSE     响应不是约定的 JSON 结构
"""
from abc import ABC, abstractmethod


class ProviderError(RuntimeError):
    """provider 错误：code 为稳定错误码，message 为可读说明。"""

    def __init__(self, code: str, message: str = ""):
        self.code = code
        super().__init__("[%s] %s" % (code, message or code))


class InferenceProvider(ABC):
    """推理 provider 基类：unified_inference 与本地实现同契约。

    返回结构：all_results[i] 为第 i 张查询图像的结果对象列表，
    结果对象需暴露 process_mask_results 所需属性（polygons / boxes / names）。
    """

    name = "base"

    @abstractmethod
    def available(self) -> tuple:
        """返回 (是否可用, 不可用原因)。可用性不含网络探测（探测在调用时进行）。"""
        raise NotImplementedError

    @abstractmethod
    def unified_inference(self, **kwargs) -> list:
        """统一推理入口（签名契约与 core.backend.unified_inference 一致）。"""
        raise NotImplementedError
