"""06 - An orchestrator with parallel research sub-agents. (Chapter 09)

The lead agent plans, sends briefs to researcher sub-agents IN PARALLEL (each
with its own empty context and only web tools), then writes the final answer
from their reports. Shared budget across the whole team.

Needs a search backend (BRAVE_API_KEY, TAVILY_API_KEY or SEARXNG_URL in .env).

    uv run python examples/06_multi_agent_research.py "claude-cli:sonnet" "ollama:qwen3.5:9b"
                                                       ^ orchestrator      ^ workers (cheaper)
"""

import sys

from harness import Agent, AgentConfig, ToolRegistry, Tracer, get_provider
from harness.builtin_tools import make_web_tools
from harness.cli import load_dotenv, printer
from harness.multi_agent import ORCHESTRATOR_SYSTEM, Specialist, Team

load_dotenv()
lead_spec = sys.argv[1] if len(sys.argv) > 1 else "ollama:qwen3.5:9b"
worker_spec = sys.argv[2] if len(sys.argv) > 2 else lead_spec

web = ToolRegistry().add(*make_web_tools())
tracer = Tracer()
team = Team(
    [
        Specialist(
            name="researcher",
            description="Searches the web and reads pages to answer one focused question with sources.",
            system="You are a meticulous web researcher. Search, open the 2-4 best sources, extract facts with URLs and dates.",
            tools=web,
        ),
        Specialist(
            name="skeptic",
            description="Checks a set of claims against independent sources and flags anything unsupported or outdated.",
            system="You are a fact-checker. For each claim find an independent source; mark it confirmed, contradicted or unverified.",
            tools=web,
        ),
    ],
    worker_provider=get_provider(worker_spec),
    max_cost_usd=1.00,
    on_event=printer,
    tracer=tracer,
)

lead = Agent(
    get_provider(lead_spec),
    ToolRegistry().add(*team.tools()),
    AgentConfig(system=ORCHESTRATOR_SYSTEM, max_turns=12, max_cost_usd=1.00),
    meter=team.meter,
    on_event=printer,
    tracer=tracer,
    name="lead",
)

question = (
    "Compare three Adelaide suburbs - Prospect, Mitcham and Woodville - for a first-home buyer: "
    "recent median house price, distance to the CBD, and public transport options. "
    "Give a short table and note how current each figure is."
)
r = lead.run(question)
print("\n" + r.text)
print(f"\nteam spend ${team.meter.usd:.4f} over {team.meter.calls} model calls | trace: {tracer.path}")
