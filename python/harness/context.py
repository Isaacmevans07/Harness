"""Context management: keeping a long-running agent inside its context window.

THE PROBLEM
The model only "knows" what is in the request. Every turn the harness re-sends
the entire history: system prompt + tool definitions + every message + every
tool result. A few web pages or a big file read and you are at 100K tokens.
Then three things go wrong:
  1. Cost: you pay for the whole prefix again every turn (caching softens it).
  2. Quality: models attend worse to the middle of very long contexts
     ("context rot"); the important early instruction gets lost.
  3. Hard limit: past the window the API simply rejects the request.

THE THREE STANDARD REMEDIES (cheapest first)
  1. Clip tool outputs at the source (tools.clip) - never let one result be huge.
  2. Clear OLD tool results: replace stale results with a short placeholder.
     The model can always call the tool again. Structure stays valid.
  3. Compact: when still too big, ask a model to summarise the older part of
     the conversation and replace it with that summary. Claude Code's
     /compact and auto-compact do exactly this.

A fourth remedy is architectural: give sub-tasks to SUB-AGENTS with their own
fresh context and only bring back their summary (multi_agent.py).
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass

from .messages import Message, has_tool_results, text, text_of
from .providers.base import Provider
from .providers.prompted import render_transcript

CLEARED = "[old tool result cleared to save context - call the tool again if you still need it]"

SUMMARY_SYSTEM = """You are compressing an AI agent's working history so it can keep going with less context.
Write a dense summary that the same agent can continue from. Include:
- the user's goal and any constraints or preferences they stated;
- key facts discovered, with EXACT values, names, file paths, URLs and numbers;
- what has been done and what worked or failed (and why);
- open questions and the concrete next steps.
Do not add anything that is not in the history. Plain text, no preamble."""


def estimate_tokens(messages: list[Message], system: str = "", tools: list | None = None) -> int:
    """Rough estimate: ~4 characters per token for English/JSON.

    Good enough for deciding WHEN to compact. For exact counts use the
    provider's token-counting endpoint (Anthropic: POST /v1/messages/count_tokens)
    or the usage numbers each response returns."""
    size = len(system) + len(json.dumps(messages)) + len(json.dumps(tools or []))
    return size // 4


@dataclass
class ContextManager:
    max_context_tokens: int = 150_000  # set below your model's real window
    compact_at: float = 0.75  # compact when the estimate passes 75% of max
    keep_recent_tool_results: int = 8
    keep_recent_messages: int = 6
    summary_provider: Provider | None = None  # a cheaper model is fine for summaries
    compactions: int = 0

    def clear_old_tool_results(self, messages: list[Message]) -> list[Message]:
        msgs = copy.deepcopy(messages)
        seen = 0
        for m in reversed(msgs):
            for b in reversed(m["content"]):
                if b["type"] == "tool_result":
                    seen += 1
                    if seen > self.keep_recent_tool_results and len(b["content"]) > 300:
                        b["content"] = CLEARED
        return msgs

    def prepare(self, messages: list[Message], provider: Provider, system: str = "", tools: list | None = None) -> list[Message]:
        msgs = self.clear_old_tool_results(messages)
        if estimate_tokens(msgs, system, tools) > self.max_context_tokens * self.compact_at:
            msgs = self.compact(msgs, self.summary_provider or provider)
        return msgs

    def compact(self, messages: list[Message], provider: Provider) -> list[Message]:
        """Summarise everything before a safe split point.

        The split must start the kept tail at an ASSISTANT message: then every
        tool_use in the tail still has its tool_result right after it, and the
        new history alternates user(summary) -> assistant -> user ... as the
        APIs require. Splitting in the wrong place gives you the classic
        "tool_result without matching tool_use" 400 error."""
        if len(messages) <= self.keep_recent_messages + 1:
            return messages
        split = None
        for i in range(len(messages) - self.keep_recent_messages, 0, -1):
            if messages[i]["role"] == "assistant":
                split = i
                break
        if split is None or split < 2:
            return messages
        head, tail = messages[:split], messages[split:]
        original_task = text_of(messages[0]["content"]) if not has_tool_results(messages[0]) else ""
        resp = provider.complete(
            system=SUMMARY_SYSTEM,
            messages=[{"role": "user", "content": [text(render_transcript(head))]}],
            tools=[],
            max_tokens=2000,
        )
        summary = text_of(resp.content).strip() or "(summary unavailable)"
        self.compactions += 1
        first: Message = {
            "role": "user",
            "content": [
                text(
                    f"[Original task]\n{original_task}\n\n"
                    f"[Summary of earlier work - the full history was compacted]\n{summary}\n\n"
                    "Continue the task from here."
                )
            ],
        }
        return [first, *tail]
