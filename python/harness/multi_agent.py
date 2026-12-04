"""Multi-agent orchestration: an orchestrator that delegates to specialist sub-agents.

THE PATTERN (orchestrator-workers)
The orchestrator is an ordinary Agent whose tools include `delegate` and
`delegate_parallel`. Calling one spins up a FRESH sub-agent (new, empty context
window, its own system prompt and its own tool set), runs it to completion,
and returns only its final report as the tool result.

WHY IT WORKS
  * Context isolation: a researcher can read 30 pages; the orchestrator only
    sees a one-page summary. This is the main benefit, more than "personas".
  * Parallelism: independent sub-tasks run at the same time.
  * Least privilege: each specialist gets only the tools it needs.
  * Cost routing: workers can use a cheaper model than the orchestrator.

WHY IT FAILS (design against these)
  * The "telephone game": the sub-agent only knows what's in the task string.
    The orchestrator must write complete briefs (goal, context, output format,
    what NOT to do).
  * Cost: multi-agent runs use many times the tokens of one agent. Share one
    CostMeter so a single budget covers the whole tree.
  * Duplicate or conflicting work, especially when several agents WRITE.
    Keep writers single, or give each its own files/worktree.
  * Unbounded recursion: here sub-agents never get delegate tools (depth 1).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from .agent import Agent, AgentConfig, Approver, EventHandler
from .pricing import CostMeter
from .providers.base import Provider
from .tools import Tool, ToolRegistry, clip
from .tracing import Tracer

SUBAGENT_RULES = """
You are a sub-agent working for an orchestrator, not talking to the end user.
- Do exactly the task in the brief; don't expand the scope.
- Finish with a concise, self-contained REPORT: findings, evidence (URLs, file paths, numbers),
  confidence, and anything you could not do. The orchestrator only sees this report."""


@dataclass
class Specialist:
    name: str
    description: str  # the orchestrator reads this to decide whom to delegate to
    system: str
    tools: ToolRegistry = field(default_factory=ToolRegistry)
    provider: Provider | None = None  # None = use the team's default worker provider
    max_turns: int = 15


class Team:
    def __init__(
        self,
        specialists: list[Specialist],
        worker_provider: Provider,
        *,
        meter: CostMeter | None = None,
        max_cost_usd: float | None = None,
        max_parallel: int = 4,
        approver: Approver | None = None,
        on_event: EventHandler | None = None,
        tracer: Tracer | None = None,
        report_chars: int = 8000,
    ):
        self.specialists = {s.name: s for s in specialists}
        self.worker_provider = worker_provider
        self.meter = meter or CostMeter()
        self.max_cost_usd = max_cost_usd
        self.max_parallel = max_parallel
        self.approver = approver
        self.on_event = on_event
        self.tracer = tracer
        self.report_chars = report_chars

    def run_specialist(self, name: str, task: str) -> str:
        spec = self.specialists.get(name)
        if spec is None:
            return f"ERROR: no specialist named {name!r}. Options: {list(self.specialists)}"
        agent = Agent(
            spec.provider or self.worker_provider,
            spec.tools,
            AgentConfig(system=spec.system + SUBAGENT_RULES, max_turns=spec.max_turns, max_cost_usd=self.max_cost_usd),
            approver=self.approver,
            on_event=self.on_event,
            tracer=self.tracer,
            meter=self.meter,  # shared: the whole team spends from one budget
            name=name,
        )
        r = agent.run(task)
        header = f"[{name} | {r.stop} | {r.turns} turns | ${r.cost_usd:.4f}]"
        return clip(f"{header}\n{r.text}", self.report_chars)

    def tools(self) -> list[Tool]:
        names = list(self.specialists)
        roster = "\n".join(f"- {s.name}: {s.description}" for s in self.specialists.values())

        def delegate(agent: str, task: str) -> str:
            return self.run_specialist(agent, task)

        def delegate_parallel(tasks: list[dict[str, Any]]) -> str:
            jobs = [(t.get("agent", ""), t.get("task", "")) for t in tasks if isinstance(t, dict)]
            if not jobs:
                return "ERROR: tasks must be a list of {agent, task} objects."
            with ThreadPoolExecutor(max_workers=min(self.max_parallel, len(jobs))) as pool:
                reports = list(pool.map(lambda j: self.run_specialist(*j), jobs))
            return "\n\n".join(reports)

        brief_help = (
            "Write the task as a complete brief: the goal, relevant context, constraints, "
            "and exactly what the report must contain. The specialist cannot see this conversation."
        )
        task_schema = {"type": "string", "description": brief_help}
        agent_schema = {"type": "string", "enum": names, "description": "Which specialist to use."}
        return [
            Tool(
                name="delegate",
                description=f"Give one task to a specialist sub-agent and get its report back.\nSpecialists:\n{roster}",
                input_schema={
                    "type": "object",
                    "properties": {"agent": agent_schema, "task": task_schema},
                    "required": ["agent", "task"],
                    "additionalProperties": False,
                },
                fn=delegate,
                parallel_safe=True,
                max_output_chars=self.report_chars + 200,
            ),
            Tool(
                name="delegate_parallel",
                description=(
                    "Run several INDEPENDENT specialist tasks at the same time and get all reports back. "
                    f"Use for breadth (e.g. research 4 suburbs at once).\nSpecialists:\n{roster}"
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "tasks": {
                            "type": "array",
                            "minItems": 1,
                            "items": {
                                "type": "object",
                                "properties": {"agent": agent_schema, "task": task_schema},
                                "required": ["agent", "task"],
                            },
                        }
                    },
                    "required": ["tasks"],
                    "additionalProperties": False,
                },
                fn=delegate_parallel,
                max_output_chars=self.report_chars * 4,
            ),
        ]


ORCHESTRATOR_SYSTEM = """You are the lead agent (orchestrator) of a small team of specialist sub-agents.
1. Plan: break the user's request into sub-tasks. Decide which can run in parallel.
2. Delegate with complete briefs (each specialist starts with an empty memory).
3. Read the reports critically. If something is missing or contradictory, delegate a follow-up.
4. Synthesize a final answer for the user yourself; cite the evidence the reports gave you.
Keep the number of sub-agents proportional to the task: a simple question needs zero or one."""
