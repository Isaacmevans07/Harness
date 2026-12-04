"""09 - Pro first, free second, cheap third: a fallback chain in practice. (Chapter 10)

    uv run python examples/09_tiered_models.py

The chain below tries your Claude Pro plan (via `claude -p`), then a local
Ollama model, then Gemini's free tier, then Claude Haiku 5.5 on the paid API.
A provider is skipped when it fails with a RETRYABLE error (rate limit, usage
limit reached, server down, not installed/running). Edit CHAIN to taste.
"""

from harness import Agent, ToolRegistry, tool
from harness.cli import load_dotenv, printer
from harness.providers import get_provider

load_dotenv()
CHAIN = "claude-cli:sonnet,ollama:qwen3.5:9b,gemini:gemini-3.8-flash,anthropic:claude-haiku-5-5"


@tool(parallel_safe=True)
def award_points_needed(cabin: str, zone: int) -> str:
    """Look up a made-up award chart (demo data only) for points needed one-way.

    Args:
        cabin: economy, premium or business.
        zone: Distance zone 1-8.
    """
    base = {"economy": 10_000, "premium": 16_000, "business": 24_000}[cabin]
    return str(base + zone * {"economy": 5_000, "premium": 8_000, "business": 15_000}[cabin])


provider = get_provider(CHAIN)
agent = Agent(provider, ToolRegistry().add(award_points_needed), on_event=printer)
r = agent.run("Using the demo award chart, how many points for business class in zone 7 vs economy in zone 7?")
print("\n" + r.text)
print(f"\nanswered by: {provider.model} | est. cost ${r.cost_usd:.4f}")
