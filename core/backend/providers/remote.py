# SPDX-License-Identifier: AGPL-3.0-or-later
"""云端推理 provider（packaging-plan.md P6）

- endpoint / token 解析自 model_store.cloud_endpoint()（环境变量优先、
  模型清单 cloud 占位兜底）；
- 请求/响应与 adapter.py 中的 JSON 契约一致；
- 一切网络与协议失败都转成带错误码的 ProviderError（§7「给错误码」），
  由上层 run_inference 包装为 status=error，不阻断应用其他功能。
"""
import os

from .base import InferenceProvider, ProviderError

_PATH = "/v1/segment"


class RemoteProvider(InferenceProvider):
    """远端 provider：HTTP POST 到自建推理服务。"""

    name = "remote"

    def __init__(self, endpoint: str = "", token: str = None, timeout: float = 60.0):
        self.endpoint = (endpoint or "").rstrip("/")
        self.token = token or None
        self.timeout = timeout

    def available(self) -> tuple:
        if not self.endpoint:
            return False, "云端·需连接（未配置 endpoint，设置 %s 后可用）" % \
                os.environ.get("VISIONMIND_CLOUD_API_BASE", "VISIONMIND_CLOUD_API_BASE")
        return True, ""

    # ---------------- 调用链 ----------------
    def unified_inference(self, **kwargs) -> list:
        import requests

        from . import adapter

        ok, reason = self.available()
        if not ok:
            raise ProviderError("CLOUD_NOT_CONFIGURED", reason)

        payload = adapter.encode_request(**kwargs)
        url = self.endpoint + _PATH
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer %s" % self.token
        try:
            resp = requests.post(url, data=adapter.request_to_json(payload),
                                 headers=headers, timeout=self.timeout)
        except requests.Timeout:
            raise ProviderError("CLOUD_TIMEOUT",
                                "云端推理请求超时（%ss）: %s" % (self.timeout, url))
        except requests.RequestException as e:
            raise ProviderError("CLOUD_UNREACHABLE",
                                "云端推理服务不可达: %s（%s）" % (url, e.__class__.__name__))
        if resp.status_code in (401, 403):
            raise ProviderError("CLOUD_AUTH",
                                "云端鉴权失败（HTTP %d），请检查访问令牌" % resp.status_code)
        if resp.status_code != 200:
            raise ProviderError("CLOUD_HTTP_%d" % resp.status_code,
                                "云端服务返回 HTTP %d: %s" %
                                (resp.status_code, (resp.text or "")[:200]))
        try:
            data = resp.json()
        except ValueError:
            raise ProviderError("CLOUD_BAD_RESPONSE", "云端响应不是合法 JSON")
        return adapter.decode_results(data)
