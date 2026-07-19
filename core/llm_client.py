"""
core/llm_client.py — httpx-based LLM 客户端（替代 openai SDK）

设计意图（mydocs/specs/2026-07-19-loongarch-zero-rust-adoption.md）：
  - 零 Rust：纯 httpx，不引入 openai SDK（其依赖 jiter = Rust）
  - OpenAI 兼容：支持 DeepSeek / Qwen3 / vLLM / Ollama 等
  - API 形状与 openai.AsyncOpenAI 对齐，便于 core/agent_loop.py 替换 import

兼容范围：
  - client.chat.completions.create(...) 返回 _CompletionResponse
  - 支持 tools / tool_choice / temperature / max_tokens / stream
  - 流式返回 AsyncIterator[_StreamChunk]

用法：
  from core.llm_client import AsyncLLMClient
  client = AsyncLLMClient(api_key="sk-xxx", base_url="https://api.deepseek.com/v1")
  resp = await client.chat.completions.create(
      model="deepseek-chat",
      messages=[{"role": "user", "content": "hi"}],
  )
  print(resp.choices[0].message.content)
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, AsyncIterator

import httpx

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 响应数据形状（与 openai SDK 兼容）
# ---------------------------------------------------------------------------


class _Function:
    def __init__(self, data: dict[str, Any]) -> None:
        self.name: str = data.get("name", "")
        self.arguments: str = data.get("arguments", "")


class _ToolCall:
    def __init__(self, data: dict[str, Any]) -> None:
        self.id: str = data.get("id", "")
        self.type: str = data.get("type", "function")
        self.function: _Function = _Function(data.get("function", {}))


class _Message:
    def __init__(self, data: dict[str, Any]) -> None:
        self.role: str = data.get("role", "assistant")
        self.content: str = data.get("content") or ""
        tool_calls_raw = data.get("tool_calls")
        if tool_calls_raw:
            self.tool_calls: list[_ToolCall] | None = [_ToolCall(t) for t in tool_calls_raw]
        else:
            self.tool_calls = None


class _Choice:
    def __init__(self, data: dict[str, Any]) -> None:
        self.index: int = data.get("index", 0)
        self.message: _Message = _Message(data.get("message", {}))
        self.finish_reason: str | None = data.get("finish_reason")


class _CompletionResponse:
    """与 openai 的 ChatCompletion 兼容。"""

    def __init__(self, data: dict[str, Any]) -> None:
        self.id: str = data.get("id", "")
        self.model: str = data.get("model", "")
        self.choices: list[_Choice] = [_Choice(c) for c in data.get("choices", [])]
        self.usage: dict[str, Any] | None = data.get("usage")

    def __repr__(self) -> str:
        return (
            f"_CompletionResponse(id={self.id!r}, model={self.model!r}, "
            f"choices={len(self.choices)}, usage={self.usage})"
        )


# ---------------------------------------------------------------------------
# 流式响应（chunk）
# ---------------------------------------------------------------------------


class _Delta:
    def __init__(self, data: dict[str, Any]) -> None:
        self.role: str | None = data.get("role")
        self.content: str | None = data.get("content")
        tool_calls_raw = data.get("tool_calls")
        if tool_calls_raw:
            self.tool_calls: list[_ToolCall] | None = [_ToolCall(t) for t in tool_calls_raw]
        else:
            self.tool_calls = None


class _StreamChoice:
    def __init__(self, data: dict[str, Any]) -> None:
        self.index: int = data.get("index", 0)
        self.delta: _Delta = _Delta(data.get("delta", {}))
        self.finish_reason: str | None = data.get("finish_reason")


class _StreamChunk:
    def __init__(self, data: dict[str, Any]) -> None:
        self.id: str = data.get("id", "")
        self.model: str = data.get("model", "")
        self.choices: list[_StreamChoice] = [_StreamChoice(c) for c in data.get("choices", [])]


# ---------------------------------------------------------------------------
# Chat Completions
# ---------------------------------------------------------------------------


class _ChatCompletionsMethods:
    """实际持有 .create() 方法；ChatCompletions 暴露为 .completions。"""

    def __init__(self, client: "AsyncLLMClient") -> None:
        self._client = client

    async def create(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: Any | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        stream: bool = False,
        timeout: float | None = None,
    ) -> _CompletionResponse | AsyncIterator[_StreamChunk]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
        }
        if tools is not None:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        if stream:
            return self._stream(payload, timeout)

        t0 = time.monotonic()
        resp = await self._client._http.post(
            "/chat/completions", json=payload, timeout=timeout or self._client.timeout,
        )
        elapsed = (time.monotonic() - t0) * 1000
        if resp.status_code != 200:
            text = resp.text[:500]
            logger.error(
                "llm_call_failed | status=%d | elapsed=%.1fms | body=%s",
                resp.status_code, elapsed, text,
            )
            raise RuntimeError(
                f"LLM call failed: status={resp.status_code}, body={text}"
            )
        data = resp.json()
        logger.debug(
            "llm_call_ok | model=%s | choices=%d | elapsed=%.1fms | usage=%s",
            model, len(data.get("choices", [])), elapsed, data.get("usage"),
        )
        return _CompletionResponse(data)

    async def _stream(
        self,
        payload: dict[str, Any],
        timeout: float | None,
    ) -> AsyncIterator[_StreamChunk]:
        """流式响应：逐 chunk yield。"""
        # 流式用更长 read timeout；连接超时仍 10s
        stream_timeout = httpx.Timeout(
            timeout or self._client.timeout,
            connect=10.0,
            read=timeout or self._client.timeout,
        )
        async with self._client._http.stream(
            "POST",
            "/chat/completions",
            json=payload,
            timeout=stream_timeout,
        ) as resp:
            if resp.status_code != 200:
                text = await resp.aread()
                raise RuntimeError(
                    f"LLM stream failed: status={resp.status_code}, body={text[:500]!r}"
                )
            async for line in resp.aiter_lines():
                if not line or not line.startswith("data:"):
                    continue
                data_str = line[len("data:"):].strip()
                if data_str == "[DONE]":
                    return
                try:
                    data = json.loads(data_str)
                except json.JSONDecodeError:
                    logger.warning("llm_stream_bad_json | line=%s", line[:200])
                    continue
                yield _StreamChunk(data)


class ChatCompletions:
    """暴露为 client.chat.completions.create(...) 形状，与 openai SDK 一致。"""

    def __init__(self, client: "AsyncLLMClient") -> None:
        self._client = client
        self.completions = _ChatCompletionsMethods(client)


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


class AsyncLLMClient:
    """httpx-based replacement for openai.AsyncOpenAI.

    支持任意 OpenAI 兼容后端：DeepSeek / Qwen3 / vLLM / Ollama / OpenAI。
    """

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout: float = 60.0,
        max_retries: int = 2,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ops-agent/0.2.0 (httpx-llm-client)",
        }
        if default_headers:
            headers.update(default_headers)

        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=httpx.Timeout(timeout, connect=10.0),
        )
        self.chat = ChatCompletions(self)

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "AsyncLLMClient":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()


# ---------------------------------------------------------------------------
# shim：让 core/agent_loop.py 可以写 `from core.llm_client import AsyncOpenAI`
# ---------------------------------------------------------------------------


# 兼容旧名称（与 openai SDK 一致），便于 import 替换
AsyncOpenAI = AsyncLLMClient


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------


def parse_tool_arguments(arguments: str) -> dict[str, Any]:
    """tool_calls[].function.arguments 是 JSON 字符串，转 dict。"""
    if not arguments:
        return {}
    try:
        return json.loads(arguments)
    except json.JSONDecodeError:
        logger.warning("tool_arguments_invalid_json | args=%s", arguments[:200])
        return {}


def make_tool_call_id() -> str:
    """生成 tool_call_id（与 openai SDK 兼容前缀）。"""
    return f"call_{uuid.uuid4().hex[:24]}"