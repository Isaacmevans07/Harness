"""Anthropic Messages API, spoken by hand with httpx (no SDK).

Writing this by hand once is the fastest way to understand what every SDK and
framework does under the hood. The whole protocol is: POST /v1/messages with
JSON, get JSON back.

This adapter also works with anything that imitates the Anthropic API:
  * Ollama >= 0.14 (base_url http://localhost:11434) - free local models
  * DeepSeek's Anthropic-format endpoint (https://api.deepseek.com/anthropic)
That is why base_url is a parameter rather than a constant.
"""

from __future__ import annotations

import copy
import os
from typing import Any

import httpx

from ..messages import Message, ToolSpec
from .base import RETRYABLE_STATUS, ModelResponse, ProviderError, Usage, with_retries

API_VERSION = "2023-06-01"  # sent as the anthropic-version header; pins the wire format


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        model: str,
        *,
        api_key: str | None = None,
        base_url: str = "https://api.anthropic.com",
        timeout: float = 120.0,
        prompt_caching: bool = True,
        client: httpx.Client | None = None,
    ):
        self.model = model
        self.api_key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY", "")
        self.base_url = base_url.rstrip("/")
        self.prompt_caching = prompt_caching
        self._client = client or httpx.Client(timeout=timeout)

    # ------------------------------------------------------------ request
    def build_request(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        max_tokens: int,
        temperature: float | None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": copy.deepcopy(messages),
        }
        if system:
            body["system"] = [{"type": "text", "text": system}]
        if tools:
            body["tools"] = copy.deepcopy(tools)
        if temperature is not None:
            body["temperature"] = temperature

        if self.prompt_caching:
            # PROMPT CACHING: the API can reuse the work it did on an identical
            # PREFIX of the prompt. Order of the prefix is tools -> system ->
            # messages, so we put a cache breakpoint at the end of the tools, at
            # the end of the system prompt, and on the latest message. On the
            # next turn everything up to that last breakpoint is a cache hit,
            # billed at ~5-10% of the normal input price. For agents (which
            # resend the same growing history every turn) this is the single
            # biggest cost saving available.
            if body.get("tools"):
                body["tools"][-1]["cache_control"] = {"type": "ephemeral"}
            if body.get("system"):
                body["system"][-1]["cache_control"] = {"type": "ephemeral"}
            if body["messages"]:
                last = body["messages"][-1]["content"]
                if last:
                    last[-1]["cache_control"] = {"type": "ephemeral"}
        return body

    def complete(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        max_tokens: int = 4096,
        temperature: float | None = None,
    ) -> ModelResponse:
        if not self.api_key:
            raise ProviderError("ANTHROPIC_API_KEY is not set (add it to your .env)", status=401)
        body = self.build_request(
            system=system, messages=messages, tools=tools, max_tokens=max_tokens, temperature=temperature
        )
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }

        def call() -> httpx.Response:
            try:
                r = self._client.post(f"{self.base_url}/v1/messages", headers=headers, json=body)
            except httpx.TransportError as e:  # DNS failure, connection reset, timeout...
                raise ProviderError(f"network error: {e}", retryable=True) from e
            if r.status_code in RETRYABLE_STATUS:
                err = ProviderError(f"HTTP {r.status_code}: {r.text[:300]}", status=r.status_code, retryable=True)
                ra = r.headers.get("retry-after")
                err.retry_after = float(ra) if ra and ra.replace(".", "", 1).isdigit() else None  # type: ignore[attr-defined]
                raise err
            if r.status_code >= 400:
                # 400 = your request is malformed (bad schema, alternation error...)
                # 401 = bad key, 403 = not allowed, 404 = wrong model name.
                raise ProviderError(f"HTTP {r.status_code}: {r.text[:1000]}", status=r.status_code)
            return r

        resp = with_retries(call)
        return self.parse_response(resp.json())

    # ----------------------------------------------------------- response
    def parse_response(self, data: dict[str, Any]) -> ModelResponse:
        content = []
        for block in data.get("content", []):
            if block["type"] == "text":
                content.append({"type": "text", "text": block["text"]})
            elif block["type"] == "tool_use":
                content.append(
                    {"type": "tool_use", "id": block["id"], "name": block["name"], "input": block.get("input") or {}}
                )
            # "thinking" blocks and others are ignored by this minimal harness.
            # NOTE: if you enable extended thinking you MUST send thinking blocks
            # back unchanged on the next turn when tools are involved.
        u = data.get("usage", {})
        usage = Usage(
            input_tokens=u.get("input_tokens", 0),
            output_tokens=u.get("output_tokens", 0),
            cache_read_tokens=u.get("cache_read_input_tokens", 0) or 0,
            cache_write_tokens=u.get("cache_creation_input_tokens", 0) or 0,
        )
        stop = data.get("stop_reason") or "other"
        if stop not in ("end_turn", "tool_use", "max_tokens", "stop_sequence", "refusal"):
            stop = "other"
        return ModelResponse(content=content, stop_reason=stop, usage=usage, model=data.get("model", self.model), raw=data)
