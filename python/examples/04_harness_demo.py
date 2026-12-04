"""04 - The full harness: file + shell tools, approvals, tracing, budget. (Chapters 04-05)

    uv run python examples/04_harness_demo.py                       # Ollama (free)
    uv run python examples/04_harness_demo.py claude-cli:sonnet     # your Pro plan
    uv run python examples/04_harness_demo.py anthropic:claude-haiku-5-5

The agent works inside ./sandbox only. Every write and every shell command
asks you first. Afterwards, open the trace in runs/ and read what happened.
"""

import sys

from harness import Agent, AgentConfig, ToolRegistry, Tracer, console_approver, get_provider
from harness.builtin_tools import make_file_tools, make_shell_tool
from harness.cli import load_dotenv, printer
from harness.tracing import summarize

load_dotenv()
model = sys.argv[1] if len(sys.argv) > 1 else "ollama:qwen3.5:9b"

tools = ToolRegistry().add(*make_file_tools("sandbox"), make_shell_tool("sandbox"))
tracer = Tracer()
agent = Agent(
    get_provider(model),
    tools,
    AgentConfig(max_turns=20, max_cost_usd=0.50),
    approver=console_approver,  # writes and shell commands need your "y"
    on_event=printer,
    tracer=tracer,
)

task = (
    "Create points.py with a function nights_needed(points: int, points_per_night: int) -> int that "
    "returns how many hotel nights a balance covers (round down, never negative, raise ValueError if "
    "points_per_night <= 0). Add test_points.py with pytest tests including edge cases, run the tests "
    "with `python -m pytest -q`, and fix anything that fails. Finish with a summary."
)
result = agent.run(task)
print("\n" + result.text)
print(f"\n[{result.stop}] {result.turns} turns, est. ${result.cost_usd:.4f}")
print(summarize(tracer.path))
