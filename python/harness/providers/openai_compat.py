"""OpenAI-compatible Chat Completions adapter.

"OpenAI-compatible" is the lingua franca of LLM APIs: Ollama, OpenRouter,
Groq, DeepSeek, Gemini (via its /openai endpoint), LM Studio, vLLM and many
more all accept the same request shape. One adapter therefore unlocks almost
every free and cheap model.

The interesting part is the TRANSLATION between our canonical (Anthropic-style)
format and OpenAI's. The two differ in three important ways:

1. System prompt: OpenAI puts it in the messages list as role "system".
2. Tool calls: OpenAI puts them in a separate `tool_calls` array on the
   assistant message, with `arguments` as a JSON *string* (not an object).
   Small models frequently produce invalid JSON there - we must cope.
3. Tool results: OpenAI uses one message per result with role "tool" and a
   `tool_call_id`, instead of blocks inside a user message.
"""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from ..messages import Message, ToolSpec
from .base import RETRYABLE_STATUS, ModelResponse, ProviderError, Usage, with_retries


def to_openai_messages(system: str, messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    for msg in messages:
        if msg["role"] == "assistant":
            text = "".join(b["text"] for b in msg["content"] if b["type"] == "text")
            calls = [
                {
                    "id": b["id"],
                    "type": "function",
                    "function": {"name": b["name"], "arguments": json.dumps(b["input"])},
                }
                for b in msg["content"]
                if b["type"] == "tool_use"
            ]
            m: dict[str, Any] = {"role": "assistant", "content": text or None}
            if calls:
                m["tool_calls"] = calls
            out.append(m)
        else:  # user
            # tool results first (they must directly follow the assistant tool_calls)
            for b in msg["content"]:
                if b["type"] == "tool_result":
                    content = b["content"]
                    if b.get("is_error"):
                        content = f"ERROR: {content}"
                    out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": content})
            text = "".join(b["text"] for b in msg["content"] if b["type"] == "text")
            if text:
                out.append({"role": "user", "content": text})
    return out


def to_openai_tools(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]},
        }
        for t in tools
    ]


def parse_arguments(raw: Any) -> tuple[dict[str, Any], str | None]:
    """Turn a tool-call `arguments` value into a dict. Returns (args, error)."""
    if isinstance(raw, dict):  # some servers (e.g. older Ollama) already give an object
        return raw, None
    if raw in (None, ""):
        return {}, None
    try:
        val = json.loads(raw)
    except json.JSONDecodeError as e:
        return {}, f"Your tool arguments were not valid JSON ({e}). You sent: {str(raw)[:500]}"
    if not isinstance(val, dict):
        return {}, f"Tool arguments must be a JSON object, got {type(val).__name__}."
    return val, None


def from_openai_response(data: dict[str, Any], model: str) -> ModelResponse:
    if not data.get("choices"):
        raise ProviderError(f"No choices in response: {str(data)[:500]}")
    choice = data["choices"][0]
    msg = choice.get("message", {})
    content: list[Any] = []
    if msg.get("content"):
        content.append({"type": "text", "text": msg["content"]})
    for i, call in enumerate(msg.get("tool_calls") or []):
        fn = call.get("function", {})
        args, err = parse_arguments(fn.get("arguments"))
        if err:
            # Keep the call (so the transcript stays consistent) but mark it so the
            # agent loop can answer with an error result and let the model retry.
            args = {"__invalid_arguments__": err}
        content.append(
            {"type": "tool_use", "id": call.get("id") or f"call_{i}", "name": fn.get("name", ""), "input": args}
        )
    finish = choice.get("finish_reason")
    has_calls = any(b["type"] == "tool_use" for b in content)
    # Some local servers report finish_reason "stop" even when they emitted tool
    # calls, so trust the presence of calls over the label.
    if has_calls:
        stop = "tool_use"
    elif finish == "length":
        stop = "max_tokens"
    elif finish in ("stop", None, "eos"):
        stop = "end_turn"
    elif finish == "content_filter":
        stop = "refusal"
    else:
        stop = "other"
    u = data.get("usage") or {}
    details = u.get("prompt_tokens_details") or {}
    usage = Usage(
        input_tokens=u.get("prompt_tokens", 0) or 0,
        output_tokens=u.get("completion_tokens", 0) or 0,
        cache_read_tokens=details.get("cached_tokens", 0) or 0,
    )
    return ModelResponse(content=content, stop_reason=stop, usage=usage, model=data.get("model", model), raw=data)


class OpenAICompatProvider:
    def __init__(
        self,
        model: str,
        *,
        base_url: str,
        api_key: str | None = None,
        api_key_env: str | None = None,
        name: str = "openai-compat",
        timeout: float = 180.0,
        extra_headers: dict[str, str] | None = None,
        extra_body: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
    ):
        self.name = name
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key or (os.environ.get(api_key_env, "") if api_key_env else "")
        self.api_key_env = api_key_env
        self.extra_headers = extra_headers or {}
        self.extra_body = extra_body or {}
        self._client = client or httpx.Client(timeout=timeout)

    def complete(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        max_tokens: int = 4096,
        temperature: float | None = None,
    ) -> ModelResponse:
        if self.api_key_env and not self.api_key:
            raise ProviderError(f"{self.api_key_env} is not set (add it to your .env)", status=401)
        body: dict[str, Any] = {
            "model": self.model,
            "messages": to_openai_messages(system, messages),
            "max_tokens": max_tokens,
            **self.extra_body,
        }
        if tools:
            body["tools"] = to_openai_tools(tools)
        if temperature is not None:
            body["temperature"] = temperature
        headers = {"content-type": "application/json", **self.extra_headers}
        if self.api_key:
            headers["authorization"] = f"Bearer {self.api_key}"

        def call() -> httpx.Response:
            try:
                r = self._client.post(f"{self.base_url}/chat/completions", headers=headers, json=body)
            except httpx.ConnectError as e:
                raise ProviderError(
                    f"could not connect to {self.base_url} ({e}). Is the server running? "
                    "(for Ollama: open the Ollama app or run `ollama serve`)",
                    retryable=True,
                ) from e
            except httpx.TransportError as e:
                raise ProviderError(f"network error: {e}", retryable=True) from e
            if r.status_code in RETRYABLE_STATUS:
                err = ProviderError(f"HTTP {r.status_code}: {r.text[:300]}", status=r.status_code, retryable=True)
                ra = r.headers.get("retry-after")
                err.retry_after = float(ra) if ra and ra.replace(".", "", 1).isdigit() else None  # type: ignore[attr-defined]
                raise err
            if r.status_code >= 400:
                raise ProviderError(f"HTTP {r.status_code}: {r.text[:1000]}", status=r.status_code)
            return r

        resp = with_retries(call)
        return from_openai_response(resp.json(), self.model)
