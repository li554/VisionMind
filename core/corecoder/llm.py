# SPDX-License-Identifier: AGPL-3.0-or-later
"""LLM provider layer - thin wrapper over OpenAI-compatible APIs.

Since most providers (DeepSeek, Qwen, Kimi, GLM, Ollama, etc.) expose an
OpenAI-compatible endpoint, we just use the openai SDK directly.  Switch
provider by changing OPENAI_BASE_URL + OPENAI_API_KEY. That's it.

For providers that are NOT OpenAI-compatible (AWS Bedrock, Google Vertex,
etc.), use the LiteLLM backend which routes to 100+ providers through a
single unified interface. Set CORECODER_PROVIDER=litellm.
"""

import json
import os
import time
import uuid
from dataclasses import dataclass, field

from openai import OpenAI, APIError, BadRequestError, RateLimitError, APITimeoutError, APIConnectionError

from core.common.url_utils import normalize_base_url, sanitize_proxy_env


class InvalidBaseURL(ValueError):
    """Base URL 无法解析。

    openai/httpx 遇到 `http://::1]` 这类地址会在构造客户端时抛
    `httpx.InvalidURL`，消息只有一句「Invalid port: ':1]'」，用户看不懂。
    这里提前归一化/校验，异常里带上人话提示，由调用方决定怎么展示。
    """


def _cancelled(cancel_event) -> bool:
    """协作式取消判据：Event 已 set 即视为用户要求中断。"""
    return cancel_event is not None and cancel_event.is_set()


def _raise_if_cancelled(cancel_event):
    """中断检查点：抛 KeyboardInterrupt，由上层（LLMWorker）转为 stopped 信号。"""
    if _cancelled(cancel_event):
        raise KeyboardInterrupt("用户中断")


def _cancel_wait(seconds: float, cancel_event=None) -> None:
    """可中断的等待：无 cancel_event 时退化为 time.sleep。

    重试退避（429 的 5/10/20s）期间用户点「停止」必须立刻生效，
    否则停止按钮要等到退避结束才有反应——这是「点了中断不中断」的成因之一。
    """
    if cancel_event is None:
        time.sleep(seconds)
        return
    if cancel_event.wait(seconds):
        raise KeyboardInterrupt("用户中断")


def _close_stream(stream) -> None:
    """尽力关闭流式响应，释放连接；关闭失败不影响中断语义。"""
    close = getattr(stream, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def message(self) -> dict:
        """Convert to OpenAI message format for appending to history."""
        msg: dict = {"role": "assistant", "content": self.content or None}
        if self.tool_calls:
            msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments),
                    },
                }
                for tc in self.tool_calls
            ]
        return msg


# pricing per million tokens: (input, output)
# sources: openai.com/api/pricing, api-docs.deepseek.com, platform.claude.com,
#          platform.moonshot.agent, alibabacloud.com/help/en/model-studio
_PRICING = {
    # OpenAI - current flagships
    "gpt-5.5": (5, 30),
    "gpt-5.4": (2.5, 15),
    "gpt-5.4-mini": (0.75, 4.5),
    "gpt-5.4-nano": (0.2, 1.25),
    "o4-mini": (1.1, 4.4),
    # OpenAI - previous gen (still widely used)
    "gpt-4.1": (2, 8),
    "gpt-4.1-mini": (0.4, 1.6),
    "gpt-4.1-nano": (0.1, 0.4),
    "gpt-4o": (2.5, 10),
    "gpt-4o-mini": (0.15, 0.6),
    # DeepSeek
    "deepseek-chat": (0.27, 1.10),
    "deepseek-reasoner": (0.55, 2.19),
    # Anthropic Claude
    "claude-opus-4-6": (5, 25),
    "claude-sonnet-4-6": (3, 15),
    "claude-haiku-4-5": (1, 5),
    # Alibaba Qwen
    "qwen3-max": (0.78, 3.9),
    "qwen3-plus": (0.26, 0.78),
    "qwen-max": (0.78, 3.9),
    # Moonshot Kimi
    "kimi-k2.5": (0.6, 3),
}


class LLM:
    def __init__(
        self,
        model: str,
        api_key: str,
        base_url: str | None = None,
        **kwargs,
    ):
        self.model = model
        # 平台存的是完整 chat.completions 端点,SDK 会自己拼路径,先归一化;
        # 顺带修掉粘贴错误的 IPv6/端口写法,修不好就抛可读异常而不是 InvalidURL
        if base_url:
            raw_base_url = base_url
            base_url, url_error = normalize_base_url(base_url)
            if url_error:
                raise InvalidBaseURL(f"{url_error}（原始值：{raw_base_url!r}）")
        # opencode-go 中转要求两个请求头(非空即可)：
        #   - X-Opencode-Session: 同一会话固定、跨会话不同(UUID v4),用于 GPU 上下文缓存
        #   - User-Agent: 需为常见 agent 工具的 UA,默认的 openai-python 会被风险拦截
        # 仅当 base_url 指向 opencode 时注入,不影响其他 provider。
        default_headers = None
        if base_url and self._is_opencode_url(base_url):
            env_ua = os.environ.get("OPENCODE_USER_AGENT", "").strip()
            default_headers = {
                # 每个 LLM 实例(≈每个 agent 会话)一个固定 UUID,多轮复用同值
                "X-Opencode-Session": str(uuid.uuid4()),
                "User-Agent": env_ua or "ClaudeCode/1.0.0 (claude-code; command-line)",
            }
        # httpx 构造 Client 时会把 NO_PROXY 的条目重写成 mounts，"[::1]" 这种写法
        # 会让 URLPattern 直接抛 InvalidURL（与 base_url 无关），先修环境变量再建客户端
        sanitize_proxy_env()
        try:
            self.client = OpenAI(
                api_key=api_key, base_url=base_url, default_headers=default_headers,
            )
        except Exception as exc:  # noqa: BLE001 - 环境类错误转成可读异常
            if type(exc).__name__ in ("InvalidURL", "ProxyError"):
                raise InvalidBaseURL(
                    f"HTTP 客户端初始化失败：{exc}。请检查 HTTP_PROXY/HTTPS_PROXY/NO_PROXY；"
                    "NO_PROXY 里的 IPv6 地址要写 ::1，不能写 [::1]。"
                ) from exc
            raise
        self.extra = kwargs  # temperature, max_tokens, etc.
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0

    @staticmethod
    def _is_opencode_url(base_url: str) -> bool:
        """判断 base_url 是否指向 opencode-go 中转(要求 X-Opencode-Session 请求头)。"""
        host = (base_url or "").lower()
        # 兼容多种常见 opencode 中转域名形态
        for marker in ("opencode", "opencode-go"):
            if marker in host:
                return True
        return False

    @property
    def estimated_cost(self) -> float | None:
        """Rough cost estimate in USD. Returns None if model not in pricing table."""
        pricing = _PRICING.get(self.model)
        if not pricing:
            return None
        input_rate, output_rate = pricing
        return (
            self.total_prompt_tokens * input_rate / 1_000_000
            + self.total_completion_tokens * output_rate / 1_000_000
        )

    def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        on_token=None,
        cancel_event=None,
    ) -> LLMResponse:
        """Send messages, stream back response, handle tool calls.

        Args:
            cancel_event: threading.Event；已 set 时立刻中断流式请求并抛
                KeyboardInterrupt。流式循环内逐块检查，因此「停止」在收到下一
                个 chunk 后立即生效（不再等整轮生成结束）。
        """
        _raise_if_cancelled(cancel_event)
        params: dict = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            **self.extra,
        }
        if tools:
            params["tools"] = tools

        # stream_options is an OpenAI extension; fall back only when the provider
        # rejects the param (400 BadRequest), not on transient errors that
        # _call_with_retry already exhausted - otherwise we'd double the retries
        params["stream_options"] = {"include_usage": True}
        try:
            stream = self._call_with_retry(params, cancel_event=cancel_event)
        except BadRequestError:
            params.pop("stream_options", None)
            stream = self._call_with_retry(params, cancel_event=cancel_event)

        content_parts: list[str] = []
        tc_map: dict[int, dict] = {}  # index -> {id, name, arguments_str}
        prompt_tok = 0
        completion_tok = 0

        for chunk in stream:
            # 每个 chunk 前检查取消：中断后必须立刻收尾并关闭 HTTP 流，
            # 否则控制台会继续打印流式内容（用户可见的「中断了还在输出」）。
            if _cancelled(cancel_event):
                _close_stream(stream)
                raise KeyboardInterrupt("用户中断")
            # usage info comes in the final chunk
            if chunk.usage:
                # some providers send usage with null fields; coerce to 0 so the
                # running totals below don't blow up on int + None
                prompt_tok = chunk.usage.prompt_tokens or 0
                completion_tok = chunk.usage.completion_tokens or 0

            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta

            # accumulate text
            if delta.content:
                content_parts.append(delta.content)
                if on_token:
                    on_token(delta.content)

            # accumulate tool calls across chunks
            if delta.tool_calls:
                for tc_delta in delta.tool_calls:
                    idx = tc_delta.index
                    if idx not in tc_map:
                        tc_map[idx] = {"id": "", "name": "", "args": ""}
                    if tc_delta.id:
                        tc_map[idx]["id"] = tc_delta.id
                    if tc_delta.function:
                        if tc_delta.function.name:
                            tc_map[idx]["name"] = tc_delta.function.name
                        if tc_delta.function.arguments:
                            tc_map[idx]["args"] += tc_delta.function.arguments

        # parse accumulated tool calls
        parsed: list[ToolCall] = []
        for idx in sorted(tc_map):
            raw = tc_map[idx]
            try:
                args = json.loads(raw["args"])
            except (json.JSONDecodeError, KeyError):
                args = {}
            parsed.append(ToolCall(id=raw["id"], name=raw["name"], arguments=args))

        self.total_prompt_tokens += prompt_tok
        self.total_completion_tokens += completion_tok

        return LLMResponse(
            content="".join(content_parts),
            tool_calls=parsed,
            prompt_tokens=prompt_tok,
            completion_tokens=completion_tok,
        )

    def _call_with_retry(self, params: dict, max_retries: int = 4, cancel_event=None):
        """Retry on transient errors with exponential backoff.

        RateLimitError（429）通常是「每分钟 token/请求配额」耗尽，SDK 内部的重试间隔
        只有数百毫秒，几乎必然再次 429。这里对 429 使用更长的退避（5s/10s/20s），
        让配额窗口有机会恢复，避免一次多步 Agent 任务被瞬时限流打断。
        """
        for attempt in range(max_retries):
            try:
                return self.client.chat.completions.create(**params)
            except RateLimitError:
                if attempt == max_retries - 1:
                    raise
                wait = min(30, 5 * (2 ** attempt))
                print(f"[LLM] 触发 429 限流，{wait}s 后重试（第 {attempt + 1}/{max_retries} 次）")
                _cancel_wait(wait, cancel_event)
            except (APITimeoutError, APIConnectionError):
                if attempt == max_retries - 1:
                    raise
                _cancel_wait(2 ** attempt, cancel_event)
            except APIError as e:
                # retry 5xx server errors but not 4xx; base APIError has no status_code so read it defensively
                status_code = getattr(e, "status_code", None)
                if status_code and status_code >= 500 and attempt < max_retries - 1:
                    _cancel_wait(2 ** attempt, cancel_event)
                else:
                    raise


class LiteLLM(LLM):
    """LLM backend via LiteLLM, supporting 100+ providers.

    Use this when your target provider is NOT OpenAI-compatible
    (AWS Bedrock, Google Vertex, Cohere, etc.) or when you want
    a single interface to switch between any provider by changing
    the model string.

    Set CORECODER_PROVIDER=litellm and use LiteLLM model strings
    like ``anthropic/claude-3-haiku``, ``bedrock/anthropic.claude-v2``,
    ``vertex_ai/gemini-pro``, etc.
    """

    def __init__(
        self,
        model: str,
        api_key: str | None = None,
        base_url: str | None = None,
        **kwargs,
    ):
        # skip LLM.__init__ which creates an OpenAI client
        self.model = model
        self.api_key = api_key
        self.base_url = base_url
        self.extra = kwargs
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0

    def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        on_token=None,
        cancel_event=None,
    ) -> LLMResponse:
        """Send messages via litellm, stream back response, handle tool calls.

        cancel_event 语义与 LLM.chat 一致：已 set 时立刻关流并抛 KeyboardInterrupt。
        """
        _raise_if_cancelled(cancel_event)
        params: dict = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            **self.extra,
        }
        if tools:
            params["tools"] = tools

        # ask for usage stats in the final chunk; litellm drops this for providers
        # that don't support it (drop_params), so it's safe to always request
        params["stream_options"] = {"include_usage": True}
        stream = self._call_with_retry(params, cancel_event=cancel_event)

        content_parts: list[str] = []
        tc_map: dict[int, dict] = {}
        prompt_tok = 0
        completion_tok = 0

        for chunk in stream:
            if _cancelled(cancel_event):
                _close_stream(stream)
                raise KeyboardInterrupt("用户中断")
            usage = getattr(chunk, "usage", None)
            if usage:
                prompt_tok = getattr(usage, "prompt_tokens", 0) or 0
                completion_tok = getattr(usage, "completion_tokens", 0) or 0

            if not getattr(chunk, "choices", None):
                continue
            delta = chunk.choices[0].delta

            if getattr(delta, "content", None):
                content_parts.append(delta.content)
                if on_token:
                    on_token(delta.content)

            if getattr(delta, "tool_calls", None):
                for tc_delta in delta.tool_calls:
                    idx = tc_delta.index
                    if idx not in tc_map:
                        tc_map[idx] = {"id": "", "name": "", "args": ""}
                    if tc_delta.id:
                        tc_map[idx]["id"] = tc_delta.id
                    if tc_delta.function:
                        if tc_delta.function.name:
                            tc_map[idx]["name"] = tc_delta.function.name
                        if tc_delta.function.arguments:
                            tc_map[idx]["args"] += tc_delta.function.arguments

        parsed: list[ToolCall] = []
        for idx in sorted(tc_map):
            raw = tc_map[idx]
            try:
                args = json.loads(raw["args"])
            except (json.JSONDecodeError, KeyError):
                args = {}
            parsed.append(ToolCall(id=raw["id"], name=raw["name"], arguments=args))

        self.total_prompt_tokens += prompt_tok
        self.total_completion_tokens += completion_tok

        return LLMResponse(
            content="".join(content_parts),
            tool_calls=parsed,
            prompt_tokens=prompt_tok,
            completion_tokens=completion_tok,
        )

    def _call_with_retry(self, params: dict, max_retries: int = 3, cancel_event=None):
        """Retry on transient errors with exponential backoff via litellm."""
        import litellm

        params["drop_params"] = True
        if self.api_key:
            params["api_key"] = self.api_key
        if self.base_url:
            params["api_base"] = self.base_url

        for attempt in range(max_retries):
            try:
                return litellm.completion(**params)
            except Exception as e:
                err = str(e).lower()
                is_transient = any(
                    kw in err
                    for kw in ["rate_limit", "timeout", "connection", "502", "503", "529"]
                )
                is_server = any(kw in err for kw in ["500", "502", "503", "504"])
                if (is_transient or is_server) and attempt < max_retries - 1:
                    _cancel_wait(2 ** attempt, cancel_event)
                else:
                    raise
