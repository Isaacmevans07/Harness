"""07 - Claude Agent SDK on your Pro subscription: Claude Code's loop as a library. (Chapter 07)

Instead of writing the loop yourself, you borrow Claude Code's: its built-in
tools, permission system, context management, subagents and hooks. You add
your own tools (as an in-process MCP server) and your own subagents.

Setup (once):
    uv sync --extra sdk
    claude            # then /login with your Claude Pro account, then /exit
    unset ANTHROPIC_API_KEY   # otherwise the SDK bills your API key instead of Pro

    uv run python examples/07_agent_sdk_pro.py

Personal use only: see chapter 07 for what the terms allow.
"""

import asyncio
import os
from typing import Any

from claude_agent_sdk import (
    AgentDefinition,
    AssistantMessage,
    ClaudeAgentOptions,
    ResultMessage,
    TextBlock,
    ToolUseBlock,
    create_sdk_mcp_server,
    query,
    tool,
)

if os.environ.get("ANTHROPIC_API_KEY"):
    print("Note: ANTHROPIC_API_KEY is set, so this run bills the API key, not your Pro plan.")


@tool(
    "points_value",
    "Estimate the cash value of frequent flyer points at a cents-per-point rate.",
    {"points": int, "cents_per_point": float},
)
async def points_value(args: dict[str, Any]) -> dict[str, Any]:
    dollars = args["points"] * args["cents_per_point"] / 100
    return {"content": [{"type": "text", "text": f"{args['points']:,} pts ~= ${dollars:,.2f}"}]}


@tool("nights_affordable", "How many award nights a points balance covers.", {"points": int, "points_per_night": int})
async def nights_affordable(args: dict[str, Any]) -> dict[str, Any]:
    if args["points_per_night"] <= 0:
        return {"content": [{"type": "text", "text": "points_per_night must be > 0"}], "is_error": True}
    return {"content": [{"type": "text", "text": str(args["points"] // args["points_per_night"])}]}


server = create_sdk_mcp_server(name="points", version="1.0.0", tools=[points_value, nights_affordable])


async def main() -> None:
    options = ClaudeAgentOptions(
        model="sonnet",
        system_prompt="You are a frugal travel-points assistant. Use the points tools for every calculation.",
        mcp_servers={"points": server},
        tools=[],  # no built-in Read/Bash/Edit: this agent only gets our tools (+ the Agent tool below)
        allowed_tools=["mcp__points__points_value", "mcp__points__nights_affordable", "Agent"],
        agents={
            "skeptic": AgentDefinition(
                description="Double-checks a points valuation and points out hidden costs (taxes, carrier charges).",
                prompt="You review travel-points advice for mistakes and hidden costs. Be brief.",
                tools=["mcp__points__points_value"],
                model="haiku",  # cheaper model for the helper
            )
        },
        max_turns=12,
        setting_sources=[],  # don't load CLAUDE.md / settings from the current folder
    )
    prompt = (
        "I have 182,450 Qantas points. Value them at 1.5 and 2.0 cents per point, and tell me how many "
        "nights at 35,000 points per night they cover. Then ask the skeptic subagent to review your answer."
    )
    async for message in query(prompt=prompt, options=options):
        if isinstance(message, AssistantMessage):
            for block in message.content:
                if isinstance(block, TextBlock) and block.text.strip():
                    print(block.text)
                elif isinstance(block, ToolUseBlock):
                    print(f"  -> {block.name} {block.input}")
        elif isinstance(message, ResultMessage):
            print(f"\n[{message.subtype}] turns={message.num_turns} est_cost=${message.total_cost_usd or 0:.4f} (not billed on Pro)")


asyncio.run(main())
