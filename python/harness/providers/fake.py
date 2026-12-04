"""A scripted fake model, for tests and offline experiments.

Testing agents against a real model is slow, costs money and is
non-deterministic. Almost all harness bugs (wrong message ordering, tool
errors not reported, budgets not enforced, infinite loops) can be caught with
a fake that replays a script. Professional agent teams test this way.
"""

from __future__ import annotations

from typing import Callable, Union

from ..messages import Message, ToolSpec
from .base import ModelResponse, Usage

Step = Union[ModelResponse, Callable[[list[Message], list[ToolSpec]], ModelResponse]]


def say(text: str, usage: Usage | None = None) -> ModelResponse:
    return ModelResponse([{"type": "text", "text": text}], "end_turn", usage or Usage(10, 5), "fake")


def call(name: str, input: dict | None = None, id: str | None = None, usage: Usage | None = None) -> ModelResponse:
    return ModelResponse(
        [{"type": "tool_use", "id": id or f"toolu_{name}", "name": name, "input": input or {}}],
        "tool_use",
        usage or Usage(10, 5),
        "fake",
    )


def calls(*items: tuple[str, dict], usage: Usage | None = None) -> ModelResponse:
    """Several tool calls in one turn (parallel tool use)."""
    return ModelResponse(
        [{"type": "tool_use", "id": f"toolu_{i}_{n}", "name": n, "input": a} for i, (n, a) in enumerate(items)],
        "tool_use",
        usage or Usage(10, 5),
        "fake",
    )


class FakeProvider:
    name = "fake"

    def __init__(self, script: list[Step] | None = None, model: str = "fake-model"):
        self.model = model
        self.script = list(script or [])
        self.requests: list[dict] = []  # what the harness sent, for assertions

    def complete(self, *, system, messages, tools, max_tokens=4096, temperature=None) -> ModelResponse:
        import copy

        self.requests.append({"system": system, "messages": copy.deepcopy(messages), "tools": tools})
        if not self.script:
            return say("(fake model: script exhausted)")
        step = self.script.pop(0)
        return step(messages, tools) if callable(step) else step
