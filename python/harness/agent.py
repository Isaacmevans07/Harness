"""The agent loop: the heart of every harness.

An "agent" is just this loop:

    messages = [user task]
    repeat:
        reply = model(system, messages, tool specs)
        append reply
        if reply has no tool calls: we're done, return its text
        run each requested tool, append the results
    until done or a limit is hit

Claude Code, Cursor, Codex, OpenAI's Agents SDK and LangGraph agents are all
elaborations of these ~10 lines. Everything else in this file is the
engineering that makes the loop SAFE and DEBUGGABLE:

  * hard limits: max turns and a dollar budget (agents can loop forever)
  * permission checks: tools marked requires_approval go through an approver,
    and with no approver configured they are DENIED (fail closed)
  * hooks: code that can inspect or veto each tool call (like Claude Code hooks)
  * errors become information: tool failures go back to the model as results
  * parallel execution of independent, parallel-safe tool calls
  * context management and tracing
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from .context import ContextManager
from .messages import Message, ToolResultBlock, ToolUseBlock, text, text_of, tool_result, tool_uses_of
from .pricing import CostMeter
from .providers.base import Provider, ProviderError, Usage
from .tools import Tool, ToolOutcome, ToolRegistry, clip
from .tracing import Tracer

DEFAULT_SYSTEM = """You are a capable, careful assistant working inside a tool-using harness.
- Think about what information you need, then use tools to get it. Do not guess facts you can check.
- Prefer small, verifiable steps. After an action, check its result before moving on.
- If a tool returns an error, read it, adjust, and try a different approach; don't repeat the identical call.
- When the task is complete, reply with a clear final answer and no further tool calls."""

DENIED = "The user denied this action. Do not retry it. Choose a different approach or ask the user."

Approver = Callable[[Tool, dict[str, Any]], bool]
BeforeTool = Callable[[str, dict[str, Any]], "str | None"]  # return a reason string to block
AfterTool = Callable[[str, dict[str, Any], ToolOutcome], ToolOutcome]
EventHandler = Callable[[str, dict[str, Any]], None]


@dataclass
class AgentConfig:
    system: str = DEFAULT_SYSTEM
    max_turns: int = 25
    max_tokens: int = 4096
    max_cost_usd: float | None = None
    temperature: float | None = None
    parallel_tool_calls: bool = True
    max_parallel: int = 8


@dataclass
class RunResult:
    text: str
    stop: str  # "done" | "max_turns" | "budget" | "max_tokens" | "error"
    turns: int
    usage: Usage
    cost_usd: float
    messages: list[Message] = field(default_factory=list)

    def __str__(self) -> str:
        return self.text


class Agent:
    def __init__(
        self,
        provider: Provider,
        tools: ToolRegistry | None = None,
        config: AgentConfig | None = None,
        *,
        approver: Approver | None = None,
        before_tool: BeforeTool | None = None,
        after_tool: AfterTool | None = None,
        on_event: EventHandler | None = None,
        tracer: Tracer | None = None,
        context: ContextManager | None = None,
        meter: CostMeter | None = None,
        name: str = "agent",
    ):
        self.provider = provider
        self.tools = tools or ToolRegistry()
        self.config = config or AgentConfig()
        self.approver = approver
        self.before_tool = before_tool
        self.after_tool = after_tool
        self.on_event = on_event
        self.tracer = tracer
        self.context = context if context is not None else ContextManager()
        self.meter = meter or CostMeter()
        self.name = name

    # --------------------------------------------------------------- events
    def emit(self, event: str, **data: Any) -> None:
        data.setdefault("agent", self.name)
        if self.tracer:
            self.tracer.write(event, **data)
        if self.on_event:
            self.on_event(event, data)

    # ----------------------------------------------------------------- run
    def run(self, task: str, history: list[Message] | None = None) -> RunResult:
        messages: list[Message] = list(history or [])
        messages.append({"role": "user", "content": [text(task)]})
        usage = Usage()
        cost_start = self.meter.usd
        tool_specs = self.tools.specs()
        self.emit("run_start", task=task, model=f"{self.provider.name}:{self.provider.model}", tools=[t["name"] for t in tool_specs])

        def result(txt: str, stop: str, turns: int) -> RunResult:
            r = RunResult(txt, stop, turns, usage, self.meter.usd - cost_start, messages)
            self.emit("run_end", stop=stop, turns=turns, cost_usd=r.cost_usd, text=txt[:2000])
            return r

        for turn in range(1, self.config.max_turns + 1):
            if self.context:
                messages = self.context.prepare(messages, self.provider, self.config.system, tool_specs)

            t0 = time.perf_counter()
            try:
                resp = self.provider.complete(
                    system=self.config.system,
                    messages=messages,
                    tools=tool_specs,
                    max_tokens=self.config.max_tokens,
                    temperature=self.config.temperature,
                )
            except ProviderError as e:
                self.emit("error", where="model", error=str(e))
                return result(f"Model call failed: {e}", "error", turn - 1)

            usage = usage + resp.usage
            call_cost = self.meter.add(resp.model or self.provider.model, resp.usage, self.provider.name)
            content = resp.content or [text("(empty response)")]
            messages.append({"role": "assistant", "content": content})
            self.emit(
                "model_response",
                turn=turn,
                stop_reason=resp.stop_reason,
                content=content,
                usage=vars(resp.usage),
                cost_usd=call_cost,
                latency_s=round(time.perf_counter() - t0, 2),
            )

            uses = tool_uses_of(content)
            if not uses:
                final = text_of(content)
                if resp.stop_reason == "max_tokens":
                    return result(final + "\n\n[truncated: hit max_tokens]", "max_tokens", turn)
                return result(final, "done", turn)

            # Budget check happens BEFORE running tools so a runaway agent stops
            # without doing more work. (The model call that crossed the line has
            # already been paid for - budgets are soft by one call.)
            if self.config.max_cost_usd is not None and self.meter.usd > self.config.max_cost_usd:
                messages.append({"role": "user", "content": [tool_result(u["id"], "Budget exhausted; not executed.", True) for u in uses]})
                return result(f"Stopped: budget of ${self.config.max_cost_usd:.2f} exceeded.", "budget", turn)

            results = self._run_tools(uses)
            messages.append({"role": "user", "content": results})  # type: ignore[typeddict-item]

        last = next((text_of(m["content"]) for m in reversed(messages) if m["role"] == "assistant"), "")
        return result(last or f"Stopped after {self.config.max_turns} turns without finishing.", "max_turns", self.config.max_turns)

    # ---------------------------------------------------------------- tools
    def _run_one(self, use: ToolUseBlock) -> ToolResultBlock:
        name, args = use["name"], dict(use["input"] or {})
        self.emit("tool_call", id=use["id"], name=name, input=args)
        tool = self.tools.get(name)

        outcome: ToolOutcome | None = None
        if self.before_tool:
            reason = self.before_tool(name, args)
            if reason:
                outcome = ToolOutcome(f"Blocked by policy: {reason}", True)
        if outcome is None and tool is not None and tool.requires_approval:
            allowed = bool(self.approver and self.approver(tool, args))
            if not allowed:
                outcome = ToolOutcome(DENIED, True)
        if outcome is None:
            t0 = time.perf_counter()
            outcome = self.tools.execute(name, args)
            self.emit("tool_timing", name=name, seconds=round(time.perf_counter() - t0, 3))
        if self.after_tool:
            outcome = self.after_tool(name, args, outcome)

        content = clip(outcome.content, tool.max_output_chars if tool else 20_000) or "(no output)"
        self.emit("tool_result", id=use["id"], name=name, is_error=outcome.is_error, content=content[:4000])
        return tool_result(use["id"], content, outcome.is_error)

    def _run_tools(self, uses: list[ToolUseBlock]) -> list[ToolResultBlock]:
        tools = [self.tools.get(u["name"]) for u in uses]
        can_parallel = (
            self.config.parallel_tool_calls
            and len(uses) > 1
            and all(t is not None and t.parallel_safe and not t.requires_approval for t in tools)
        )
        if can_parallel:
            with ThreadPoolExecutor(max_workers=min(self.config.max_parallel, len(uses))) as pool:
                return list(pool.map(self._run_one, uses))  # map preserves order
        return [self._run_one(u) for u in uses]


# ------------------------------------------------------------ approvers


def console_approver(tool: Tool, args: dict[str, Any]) -> bool:
    """Ask on the terminal. The human-in-the-loop for risky actions."""
    import json

    print(f"\n⚠  The agent wants to run {tool.name}:")
    print("   " + json.dumps(args, indent=2)[:2000].replace("\n", "\n   "))
    return input("   Allow? [y/N] ").strip().lower() in ("y", "yes")


def allow_all(tool: Tool, args: dict[str, Any]) -> bool:
    """For sandboxes and tests ONLY. Never in a harness that touches your real files or accounts."""
    return True
