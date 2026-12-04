"""Prompted tool calling: tool use for models that have NO native tool API.

Before providers added native "function calling" (2023), every agent worked
like this: describe the tools in the prompt, ask the model to answer in a
strict text format, parse that text, run the tool, paste the result back in.
Native tool calling is the same idea with the format enforced by the provider
(the model was fine-tuned on it, and constrained decoding may guarantee valid
JSON).

We use it here for one very practical reason: it lets ANY text-in/text-out
backend drive our harness's tools - including `claude -p` on your Claude Pro
subscription (see claude_cli.py), which has no "here are my custom tools"
parameter of its own.

Trade-offs to remember:
  * More fragile: the model may emit malformed JSON (we parse leniently and the
    agent loop feeds errors back so it can retry).
  * The whole transcript is re-rendered as text every turn.
  * Strong models (Claude, GPT, Gemini, Qwen 3.x) follow this format reliably;
    tiny local models often do not.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any

from ..messages import Block, Message, ToolSpec

PROTOCOL = """\
# Tool protocol
You can call tools. Every reply you write MUST be exactly one JSON object and nothing else.

To call one or more tools, reply:
{"tool_calls": [{"name": "<tool name>", "input": {<arguments matching the tool's input_schema>}}]}

When you are finished and want to answer the user, reply:
{"final": "<your complete answer for the user>"}

Rules: no prose outside the JSON, no markdown fences, never invent tool results -
wait for the <tool_result> that follows your call.

# Available tools
"""


def render_tool_protocol(tools: list[ToolSpec]) -> str:
    if not tools:
        return 'Reply with exactly one JSON object: {"final": "<your answer>"}'
    lines = [PROTOCOL]
    for t in tools:
        lines.append(f"## {t['name']}\n{t['description']}\ninput_schema: {json.dumps(t['input_schema'])}\n")
    return "\n".join(lines)


def render_transcript(messages: list[Message]) -> str:
    """Serialise the conversation as tagged text the model can read."""
    out: list[str] = []
    for m in messages:
        for b in m["content"]:
            if b["type"] == "text":
                out.append(f"<{m['role']}>\n{b['text']}\n</{m['role']}>")
            elif b["type"] == "tool_use":
                call = {"tool_calls": [{"name": b["name"], "input": b["input"]}]}
                out.append(f"<assistant>\n{json.dumps(call)}\n</assistant>")
            elif b["type"] == "tool_result":
                err = " error=\"true\"" if b.get("is_error") else ""
                out.append(f"<tool_result id=\"{b['tool_use_id']}\"{err}>\n{b['content']}\n</tool_result>")
    out.append("Write your next reply now: exactly one JSON object.")
    return "\n\n".join(out)


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


def _first_json_object(text: str) -> dict[str, Any] | None:
    """Find the first top-level {...} that parses as JSON (lenient)."""
    cleaned = _FENCE.sub("", text.strip())
    try:
        val = json.loads(cleaned)
        return val if isinstance(val, dict) else None
    except json.JSONDecodeError:
        pass
    # scan for a balanced object, respecting strings
    start = cleaned.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(cleaned)):
            ch = cleaned[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            elif ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        val = json.loads(cleaned[start : i + 1])
                        if isinstance(val, dict):
                            return val
                    except json.JSONDecodeError:
                        break
        start = cleaned.find("{", start + 1)
    return None


def parse_reply(text: str) -> list[Block]:
    """Model text -> canonical content blocks (tool_use or text)."""
    obj = _first_json_object(text)
    if obj is None:
        # Not JSON at all: treat it as a final answer rather than crashing.
        return [{"type": "text", "text": text.strip()}]
    calls = obj.get("tool_calls")
    if isinstance(calls, list) and calls:
        blocks: list[Block] = []
        for c in calls:
            if not isinstance(c, dict) or "name" not in c:
                continue
            inp = c.get("input") if isinstance(c.get("input"), dict) else {}
            blocks.append({"type": "tool_use", "id": f"toolu_{uuid.uuid4().hex[:12]}", "name": str(c["name"]), "input": inp})
        if blocks:
            return blocks
    if "final" in obj:
        return [{"type": "text", "text": str(obj["final"])}]
    return [{"type": "text", "text": text.strip()}]
