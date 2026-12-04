"""The Provider interface: the ONLY thing the agent loop knows about models.

A provider takes (system prompt, message history, tool specs) and returns the
model's next message plus metadata. It does not loop, does not run tools and
does not remember anything between calls. LLM APIs are stateless: the harness
re-sends the whole conversation every turn. That single fact explains most of
harness engineering (context limits, cost growth, prompt caching, compaction).
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Protocol

from ..messages import Block, Message, ToolSpec

StopReason = Literal["end_turn", "tool_use", "max_tokens", "stop_sequence", "refusal", "other"]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )


@dataclass
class ModelResponse:
    content: list[Block]
    stop_reason: StopReason
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    raw: Any = None  # the untouched provider JSON, handy when debugging


class ProviderError(Exception):
    """Raised for provider failures. `retryable` tells routers they may try elsewhere."""

    def __init__(self, message: str, *, status: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class Provider(Protocol):
    name: str  # e.g. "anthropic", "ollama", "claude-cli"
    model: str

    def complete(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        max_tokens: int = 4096,
        temperature: float | None = None,
    ) -> ModelResponse: ...


# --------------------------------------------------------------- retries

RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504, 529}


def with_retries(
    fn: Callable[[], Any],
    *,
    attempts: int = 5,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    sleep: Callable[[float], None] | None = None,
) -> Any:
    """Call fn(); on a retryable ProviderError wait and try again.

    Exponential backoff WITH JITTER: delay = base * 2^n, randomised. Jitter
    matters: if 50 agents all hit a 429 at once and all retry after exactly 2s
    they collide again ("thundering herd"). If the server sent Retry-After we
    honour it instead, because the server knows better than our guess.
    """
    last: ProviderError | None = None
    for n in range(attempts):
        try:
            return fn()
        except ProviderError as e:
            if not e.retryable or n == attempts - 1:
                raise
            last = e
            retry_after = getattr(e, "retry_after", None)
            delay = retry_after if retry_after else min(max_delay, base_delay * (2**n))
            (sleep or time.sleep)(delay * (0.5 + random.random() / 2) if not retry_after else delay)
    assert last is not None
    raise last
