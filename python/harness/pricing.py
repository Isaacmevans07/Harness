"""Token prices and a thread-safe cost meter.

Prices are USD per MILLION tokens, copied from each provider's pricing page on
2026-12-04. THEY CHANGE - re-check before relying on them, and treat the
meter as an estimate (your provider's invoice is the truth).

Why bother tracking cost in a learning harness? Because agents spend money in
a way chat does not: every turn re-sends the whole history, so cost grows
roughly with the SQUARE of the number of turns, and a multi-agent run can use
~15x the tokens of a chat. A budget cap is the seatbelt.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from .providers.base import Usage


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float | None = None  # defaults to 10% of input when unknown
    cache_write: float | None = None  # defaults to 125% of input when unknown


PRICES: dict[str, Price] = {
    # Anthropic API (platform.claude.com/docs/en/about-claude/pricing)
    "claude-fable-5-2": Price(8.0, 40.0, 0.20, 10.0),
    "claude-opus-5-5": Price(4.0, 20.0, 0.20, 5.0),
    "claude-sonnet-5-5": Price(2.0, 10.0, 0.10, 2.50),
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),  # prompts <= 100K tokens; see LONG_PROMPT below
    "claude-haiku-4-5": Price(1.0, 5.0, 0.10, 1.25),
    # DeepSeek (api-docs.deepseek.com) - PEAK rates; off-peak is half
    "deepseek-flash": Price(0.30, 1.20, 0.006),
    "deepseek-v4-pro": Price(1.32, 3.96, 0.044),
    # Gemini API paid tier (free tier exists for Flash models; see chapter 10)
    "gemini-3.8-flash": Price(0.75, 3.75),
    "gemini-3.5-flash-lite": Price(0.30, 2.50),
    "gemini-2.5-flash-lite": Price(0.10, 0.40),
}

# Haiku 5.5 is priced by prompt length: above 100K input tokens every rate is 5x.
LONG_PROMPT = {"claude-haiku-5-5": (100_000, Price(0.50, 2.50, 0.05, 0.625))}

FREE_PREFIXES = ("ollama", "lmstudio", "claude-cli")  # local, or covered by your Pro plan


def lookup(model: str) -> Price | None:
    m = model.split("/")[-1].lower()
    if m in PRICES:
        return PRICES[m]
    for key, price in PRICES.items():  # tolerate dated suffixes like claude-sonnet-5-5-20260928
        if m.startswith(key):
            return price
    return None


def cost_usd(model: str, usage: Usage, provider: str = "") -> float:
    if provider.startswith(FREE_PREFIXES) or model.endswith(":free") or model.startswith(FREE_PREFIXES):
        return 0.0
    price = lookup(model)
    if price is None:
        return 0.0
    base = model.split("/")[-1].lower()
    for key, (threshold, long_price) in LONG_PROMPT.items():
        total_in = usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
        if base.startswith(key) and total_in > threshold:
            price = long_price
    cr = price.cache_read if price.cache_read is not None else price.input * 0.1
    cw = price.cache_write if price.cache_write is not None else price.input * 1.25
    return (
        usage.input_tokens * price.input
        + usage.output_tokens * price.output
        + usage.cache_read_tokens * cr
        + usage.cache_write_tokens * cw
    ) / 1_000_000


class CostMeter:
    """Shared between an orchestrator and its sub-agents so ONE budget covers the whole tree."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.usage = Usage()
        self.usd = 0.0
        self.calls = 0

    def add(self, model: str, usage: Usage, provider: str = "") -> float:
        c = cost_usd(model, usage, provider)
        with self._lock:
            self.usage = self.usage + usage
            self.usd += c
            self.calls += 1
        return c
