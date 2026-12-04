"""Fallback chains: try your cheapest acceptable option first, degrade gracefully.

This implements the course's money strategy in code:
    1. Claude Pro subscription (claude-cli)     - already paid for
    2. Free tiers (Ollama local, Gemini free, OpenRouter :free)
    3. Cheapest paid model that does the job (e.g. claude-haiku-5-5, deepseek-flash)

A FallbackProvider wraps several providers and moves to the next one when the
current one fails with a RETRYABLE error (rate limit, quota exhausted, server
down, network). Non-retryable errors (bad request, bad key) are re-raised
immediately because the next provider would probably fail the same way and
you want to see the bug. Missing/invalid keys (401/403) DO fall through, so a
chain can list providers you haven't configured yet.

GOTCHA: different models behave differently. A conversation started on Claude
and continued on a 9B local model may degrade sharply mid-task. For important
runs, prefer "pick one model per run" over "switch mid-run"; set
`sticky=True` to stay on whichever provider first succeeded.
"""

from __future__ import annotations

import logging

from ..messages import Message, ToolSpec
from .base import ModelResponse, Provider, ProviderError

log = logging.getLogger(__name__)


class FallbackProvider:
    name = "fallback"

    def __init__(self, providers: list[Provider], *, sticky: bool = True):
        if not providers:
            raise ValueError("need at least one provider")
        self.providers = providers
        self.sticky = sticky
        self._current = 0

    @property
    def model(self) -> str:  # type: ignore[override]
        p = self.providers[self._current]
        return f"{p.name}:{p.model}"

    def complete(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        max_tokens: int = 4096,
        temperature: float | None = None,
    ) -> ModelResponse:
        errors: list[str] = []
        start = self._current if self.sticky else 0
        for i in range(start, len(self.providers)):
            p = self.providers[i]
            try:
                resp = p.complete(system=system, messages=messages, tools=tools, max_tokens=max_tokens, temperature=temperature)
                if self.sticky:
                    self._current = i
                return resp
            except ProviderError as e:
                errors.append(f"{p.name}:{p.model} -> {e}")
                # 401/403 = this provider isn't set up (no/bad key): skip it.
                # Other non-retryable errors (400 bad request) are bugs: surface them.
                if not e.retryable and e.status not in (401, 403):
                    raise
                log.warning("provider %s:%s failed (%s); falling back", p.name, p.model, e)
        raise ProviderError("all providers failed:\n  " + "\n  ".join(errors), retryable=True)
