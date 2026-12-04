"""Tools: turn ordinary Python functions into things a model can call.

THE KEY IDEA
The model never sees or runs your code. It only sees a NAME, a DESCRIPTION and
a JSON SCHEMA for the arguments. It replies "please call read_file with
{"path": "notes.txt"}"; YOUR harness runs the function and sends back the
result as text. So the quality of a tool, from the model's point of view, is
almost entirely the quality of its name, description and schema. Write them
like documentation for a smart new colleague who cannot read your source.

This module builds the schema automatically from type hints and the docstring,
the same trick used by FastAPI, Pydantic AI, the MCP Python SDK and the OpenAI
Agents SDK:

    @tool
    def read_file(path: str, max_lines: int = 200) -> str:
        '''Read a UTF-8 text file from the workspace.

        Args:
            path: File path relative to the workspace root.
            max_lines: Stop after this many lines.
        '''
"""

from __future__ import annotations

import inspect
import json
import re
import types
import typing
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, get_args, get_origin, get_type_hints

from .messages import ToolSpec

# ------------------------------------------------------------ schema builder


def _is_typeddict(tp: Any) -> bool:
    return isinstance(tp, type) and issubclass(tp, dict) and hasattr(tp, "__annotations__") and hasattr(tp, "__total__")


def type_to_schema(tp: Any) -> dict[str, Any]:
    """Map a Python type hint to a JSON Schema fragment."""
    origin = get_origin(tp)
    args = get_args(tp)

    if origin is typing.Annotated:
        base, *meta = args
        schema = type_to_schema(base)
        for m in meta:
            if isinstance(m, str):
                schema["description"] = m
        return schema
    if origin in (typing.Union, types.UnionType):
        non_none = [a for a in args if a is not type(None)]
        if len(non_none) == 1:
            return type_to_schema(non_none[0])
        return {"anyOf": [type_to_schema(a) for a in non_none]}
    if origin is Literal:
        vals = list(args)
        kinds = {type(v) for v in vals}
        t = {str: "string", int: "integer", float: "number", bool: "boolean"}.get(kinds.pop(), "string") if len(kinds) == 1 else None
        return {"type": t, "enum": vals} if t else {"enum": vals}
    if origin in (list, tuple, set, frozenset) or tp in (list, tuple, set):
        item = args[0] if args else Any
        return {"type": "array", "items": type_to_schema(item) if item is not Any else {}}
    if origin is dict or tp is dict:
        return {"type": "object"}
    if _is_typeddict(tp):
        hints = get_type_hints(tp, include_extras=True)
        required = sorted(getattr(tp, "__required_keys__", set(hints)))
        return {
            "type": "object",
            "properties": {k: type_to_schema(v) for k, v in hints.items()},
            "required": required,
        }
    simple = {str: "string", int: "integer", float: "number", bool: "boolean"}
    if tp in simple:
        return {"type": simple[tp]}
    if tp is Any or tp is inspect.Parameter.empty:
        return {}
    return {"type": "string"}  # fallback: ask for a string, the function can parse it


_ARGS_HEADER = re.compile(r"^\s*(Args|Arguments|Parameters):\s*$", re.IGNORECASE)
_ARG_LINE = re.compile(r"^\s{2,}(\w+)\s*(?:\([^)]*\))?\s*:\s*(.*)$")


def parse_docstring(doc: str | None) -> tuple[str, dict[str, str]]:
    """Google-style docstring -> (description, {param: description})."""
    if not doc:
        return "", {}
    doc = inspect.cleandoc(doc)
    lines = doc.splitlines()
    desc_lines: list[str] = []
    params: dict[str, str] = {}
    i = 0
    while i < len(lines) and not _ARGS_HEADER.match(lines[i]):
        desc_lines.append(lines[i])
        i += 1
    current = None
    for line in lines[i + 1 :]:
        if re.match(r"^\S", line):  # a new top-level section (Returns:, Raises:...)
            current = None
            continue
        m = _ARG_LINE.match(line)
        if m and (len(line) - len(line.lstrip())) <= 8:
            current = m.group(1)
            params[current] = m.group(2).strip()
        elif current and line.strip():
            params[current] += " " + line.strip()
    return "\n".join(desc_lines).strip(), params


def build_schema(fn: Callable[..., Any]) -> dict[str, Any]:
    sig = inspect.signature(fn)
    hints = get_type_hints(fn, include_extras=True)
    _, param_docs = parse_docstring(fn.__doc__)
    props: dict[str, Any] = {}
    required: list[str] = []
    for name, p in sig.parameters.items():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) or name in ("self", "ctx"):
            continue
        schema = type_to_schema(hints.get(name, str))
        if name in param_docs and "description" not in schema:
            schema["description"] = param_docs[name]
        if p.default is not inspect.Parameter.empty:
            if p.default is not None:
                schema["default"] = p.default
        else:
            required.append(name)
        props[name] = schema
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


# ------------------------------------------------------------ Tool + registry


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    fn: Callable[..., Any]
    # Safety metadata, used by the agent loop (chapter 13):
    requires_approval: bool = False  # ask a human before running (writes, shell, money, messages)
    parallel_safe: bool = False  # no shared side effects, so it may run concurrently with other parallel_safe calls
    max_output_chars: int = 20_000

    @property
    def spec(self) -> ToolSpec:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


def tool(
    fn: Callable[..., Any] | None = None,
    *,
    name: str | None = None,
    description: str | None = None,
    requires_approval: bool = False,
    parallel_safe: bool = False,
    max_output_chars: int = 20_000,
) -> Any:
    """Decorator: @tool or @tool(requires_approval=True)."""

    def wrap(f: Callable[..., Any]) -> Tool:
        desc, _ = parse_docstring(f.__doc__)
        return Tool(
            name=name or f.__name__,
            description=description or desc or f.__name__,
            input_schema=build_schema(f),
            fn=f,
            requires_approval=requires_approval,
            parallel_safe=parallel_safe,
            max_output_chars=max_output_chars,
        )

    return wrap(fn) if fn is not None else wrap


@dataclass
class ToolOutcome:
    content: str
    is_error: bool = False


def _coerce(value: Any, schema: dict[str, Any]) -> Any:
    """Small models often send "5" for an integer or "true" for a boolean. Be forgiving."""
    t = schema.get("type")
    try:
        if t == "integer" and isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
            return int(value)
        if t == "number" and isinstance(value, str):
            return float(value)
        if t == "boolean" and isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        if t == "array" and isinstance(value, str) and value.strip().startswith("["):
            return json.loads(value)
    except (ValueError, json.JSONDecodeError):
        pass
    return value


def clip(text: str, limit: int) -> str:
    """Keep the head and tail of long output. The middle of a log is rarely what matters."""
    if len(text) <= limit:
        return text
    head = int(limit * 0.7)
    tail = limit - head
    omitted = len(text) - limit
    return f"{text[:head]}\n\n[... {omitted} characters omitted to save context ...]\n\n{text[-tail:]}"


@dataclass
class ToolRegistry:
    tools: dict[str, Tool] = field(default_factory=dict)

    def add(self, *items: Tool | Callable[..., Any]) -> "ToolRegistry":
        for t in items:
            t = t if isinstance(t, Tool) else tool(t)
            if t.name in self.tools:
                raise ValueError(f"duplicate tool name {t.name!r}")
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", t.name):
                # Anthropic and OpenAI both require ^[a-zA-Z0-9_-]{1,64}$ for tool names.
                raise ValueError(f"tool name {t.name!r} must match [A-Za-z0-9_-]{{1,64}} (provider limit)")
            self.tools[t.name] = t
        return self

    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)

    def specs(self) -> list[ToolSpec]:
        return [t.spec for t in self.tools.values()]

    def __len__(self) -> int:
        return len(self.tools)

    def execute(self, name: str, args: dict[str, Any]) -> ToolOutcome:
        """Run a tool and ALWAYS return text. Never let an exception escape into
        the agent loop: an error is information the model can act on ("file not
        found, try listing the directory"), so we report it as a tool result."""
        t = self.tools.get(name)
        if t is None:
            return ToolOutcome(f"Unknown tool {name!r}. Available tools: {', '.join(self.tools)}", True)
        if "__invalid_arguments__" in args:
            return ToolOutcome(str(args["__invalid_arguments__"]), True)
        props = t.input_schema.get("properties", {})
        missing = [r for r in t.input_schema.get("required", []) if r not in args]
        if missing:
            return ToolOutcome(f"Missing required argument(s) {missing} for {name}. Schema: {json.dumps(t.input_schema)}", True)
        unknown = [k for k in args if k not in props]
        if unknown and t.input_schema.get("additionalProperties") is False:
            return ToolOutcome(f"Unknown argument(s) {unknown} for {name}. Valid arguments: {list(props)}", True)
        kwargs = {k: _coerce(v, props.get(k, {})) for k, v in args.items() if k in props}
        try:
            result = t.fn(**kwargs)
        except Exception as e:  # noqa: BLE001 - deliberately broad, see docstring
            return ToolOutcome(f"{type(e).__name__}: {e}", True)
        if isinstance(result, ToolOutcome):
            return ToolOutcome(clip(result.content, t.max_output_chars), result.is_error)
        if not isinstance(result, str):
            result = json.dumps(result, indent=2, default=str)
        return ToolOutcome(clip(result, t.max_output_chars))
