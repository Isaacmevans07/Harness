"""05 - Plug MCP servers into your own harness. (Chapter 06)

Starts two MCP servers as child processes - one written from scratch, one
built with the official SDK - lists their tools, and lets an agent use them.

    uv sync --extra mcp
    uv run python examples/05_mcp_demo.py [model-spec]
"""

import sys
from pathlib import Path

from harness import Agent, ToolRegistry, get_provider
from harness.cli import load_dotenv, printer
from harness.mcp_client import StdioMCPClient

load_dotenv()
HERE = Path(__file__).resolve().parents[1]
model = sys.argv[1] if len(sys.argv) > 1 else "ollama:qwen3.5:9b"

with StdioMCPClient([sys.executable, str(HERE / "mcp_servers" / "tiny_server.py")]) as tiny, \
     StdioMCPClient([sys.executable, str(HERE / "mcp_servers" / "notes_server.py")]) as notes:
    for c in (tiny, notes):
        print(f"{c.server_info.get('name')}: {c.era} protocol {c.version}")
        for t in c.list_tools():
            print(f"   - {t['name']}: {t.get('description', '')[:70]}")

    tools = ToolRegistry().add(*tiny.as_tools("tiny"), *notes.as_tools("notes"))
    agent = Agent(get_provider(model), tools, on_event=printer)
    r = agent.run(
        "I have 182,450 Qantas points. Value them at 1.6 cents per point, then save a note titled "
        "'Points valuation' with the result. Finally search my notes for 'points' to confirm it saved."
    )
    print("\n" + r.text)
