"""Canonical message format used everywhere inside the harness.

WHY A CANONICAL FORMAT?
Every provider speaks a slightly different JSON dialect (Anthropic "Messages",
OpenAI "Chat Completions", Gemini, ...). If the agent loop talked to each one
directly it would be full of if/else branches. Instead the loop only ever sees
ONE format, and each provider adapter translates at the edge. This is the
classic "adapter" pattern from your OO courses, applied to LLM APIs.

We use Anthropic's content-block format as the canonical one because it is the
most explicit: a message is a role plus a LIST of typed blocks, so text, tool
calls and tool results can be mixed and each tool call has a stable id.

    {"role": "assistant", "content": [
        {"type": "text", "text": "Let me check."},
        {"type": "tool_use", "id": "toolu_1", "name": "read_file", "input": {"path": "a.txt"}}
    ]}
    {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "hello", "is_error": False}
    ]}

Plain dicts (not classes) are used on purpose: they serialise straight to JSON
for traces, and they are exactly what goes over the wire for Anthropic.
TypedDicts give your editor autocomplete without any runtime cost.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal, NotRequired, TypedDict, Union


class TextBlock(TypedDict):
    type: Literal["text"]
    text: str


class ToolUseBlock(TypedDict):
    type: Literal["tool_use"]
    id: str
    name: str
    input: dict[str, Any]


class ToolResultBlock(TypedDict):
    type: Literal["tool_result"]
    tool_use_id: str
    content: str
    is_error: NotRequired[bool]


Block = Union[TextBlock, ToolUseBlock, ToolResultBlock]


class Message(TypedDict):
    role: Literal["user", "assistant"]
    content: list[Block]


class ToolSpec(TypedDict):
    """What the MODEL sees about a tool: never the code, only this description."""

    name: str
    description: str
    input_schema: dict[str, Any]


# ---------------------------------------------------------------- helpers


def text(t: str) -> TextBlock:
    return {"type": "text", "text": t}


def user(t: str) -> Message:
    return {"role": "user", "content": [text(t)]}


def assistant(t: str) -> Message:
    return {"role": "assistant", "content": [text(t)]}


def tool_use(name: str, input: dict[str, Any], id: str | None = None) -> ToolUseBlock:
    return {"type": "tool_use", "id": id or f"toolu_{uuid.uuid4().hex[:12]}", "name": name, "input": input}


def tool_result(tool_use_id: str, content: str, is_error: bool = False) -> ToolResultBlock:
    block: ToolResultBlock = {"type": "tool_result", "tool_use_id": tool_use_id, "content": content}
    if is_error:
        block["is_error"] = True
    return block


def text_of(blocks: list[Block]) -> str:
    """Concatenate the text blocks of a message (ignores tool blocks)."""
    return "".join(b["text"] for b in blocks if b["type"] == "text")


def tool_uses_of(blocks: list[Block]) -> list[ToolUseBlock]:
    return [b for b in blocks if b["type"] == "tool_use"]  # type: ignore[misc]


def has_tool_results(msg: Message) -> bool:
    return any(b["type"] == "tool_result" for b in msg["content"])
