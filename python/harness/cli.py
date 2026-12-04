"""Interactive command-line agent: your own mini Claude Code.

    uv run python -m harness.cli --model ollama:qwen3.5:9b --tools files,shell --workspace ./sandbox
    uv run python -m harness.cli --model claude-cli:sonnet --tools files,web
    uv run python -m harness.cli --model "claude-cli:sonnet,ollama:qwen3.5:9b"     # fallback chain

Type a task, watch the agent work, approve risky actions. Commands:
  /reset   start a fresh conversation      /cost   show spend so far
  /trace   show the trace file path        /quit   exit
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .agent import Agent, AgentConfig, console_approver
from .builtin_tools import make_file_tools, make_memory_tools, make_shell_tool, make_web_tools
from .mcp_client import StdioMCPClient
from .providers import get_provider
from .tools import ToolRegistry
from .tracing import Tracer, summarize


def load_dotenv(path: str = ".env") -> None:
    """Tiny .env loader so you don't need python-dotenv. Never commit your .env."""
    for candidate in (Path(path), Path(__file__).resolve().parents[2] / ".env"):
        if candidate.is_file():
            for line in candidate.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                v = v.strip()
                if v[:1] in ('"', "'") and v[1:].find(v[0]) != -1:
                    v = v[1 : 1 + v[1:].find(v[0])]  # quoted value: keep everything inside the quotes
                else:
                    v = v.split(" #", 1)[0].strip()  # strip inline comments
                    if v.startswith("#"):
                        v = ""
                if v:  # empty means "not configured": don't set an empty variable
                    os.environ.setdefault(k.strip(), v)
            return


def printer(event: str, data: dict) -> None:
    who = data.get("agent", "agent")
    prefix = "" if who == "agent" else f"[{who}] "
    if event == "model_response":
        for b in data["content"]:
            if b["type"] == "text" and b["text"].strip() and data["stop_reason"] == "tool_use":
                print(f"\033[90m{prefix}{b['text'].strip()}\033[0m")
    elif event == "tool_call":
        args = json.dumps(data["input"])
        print(f"\033[36m{prefix}→ {data['name']}({args[:160]}{'...' if len(args) > 160 else ''})\033[0m")
    elif event == "tool_result" and data["is_error"]:
        print(f"\033[31m{prefix}  ✗ {data['content'][:200]}\033[0m")
    elif event == "error":
        print(f"\033[31m{prefix}error: {data['error']}\033[0m")


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    ap = argparse.ArgumentParser(description="Course agent harness CLI")
    ap.add_argument("--model", default=os.environ.get("HARNESS_MODEL", "ollama:qwen3.5:9b"))
    ap.add_argument("--tools", default="files", help="comma list: files,shell,web,memory")
    ap.add_argument("--workspace", default="./sandbox")
    ap.add_argument("--mcp", action="append", default=[], help='MCP server as "name=command args", repeatable')
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--budget", type=float, default=1.0, help="max USD per task (paid providers)")
    ap.add_argument("--system", default=None, help="path to a system prompt file")
    args = ap.parse_args(argv)

    registry = ToolRegistry()
    wanted = {t.strip() for t in args.tools.split(",") if t.strip()}
    if "files" in wanted:
        registry.add(*make_file_tools(args.workspace))
    if "shell" in wanted:
        registry.add(make_shell_tool(args.workspace))
    if "web" in wanted:
        registry.add(*make_web_tools())
    if "memory" in wanted:
        registry.add(*make_memory_tools(Path.home() / ".agent-course" / "memory.jsonl"))
    clients = []
    for spec in args.mcp:
        name, _, cmd = spec.partition("=")
        client = StdioMCPClient(cmd.split()).connect()
        clients.append(client)
        registry.add(*client.as_tools(name))
        print(f"connected MCP server {name!r} ({client.era} protocol {client.version})")

    system = Path(args.system).read_text(encoding="utf-8") if args.system else AgentConfig().system
    system += f"\n\nYour workspace folder is {Path(args.workspace).resolve()}. File paths are relative to it."
    provider = get_provider(args.model)
    tracer = Tracer()
    agent = Agent(
        provider,
        registry,
        AgentConfig(system=system, max_turns=args.max_turns, max_cost_usd=args.budget),
        approver=console_approver,
        on_event=printer,
        tracer=tracer,
    )
    print(f"model: {args.model} | tools: {', '.join(registry.tools) or 'none'} | trace: {tracer.path}")
    history = None
    try:
        while True:
            try:
                task = input("\n\033[1myou>\033[0m ").strip()
            except EOFError:
                break
            if not task:
                continue
            if task in ("/quit", "/exit"):
                break
            if task == "/reset":
                history = None
                print("(new conversation)")
                continue
            if task == "/cost":
                print(f"spent ${agent.meter.usd:.4f} over {agent.meter.calls} model calls ({agent.meter.usage})")
                continue
            if task == "/trace":
                print(summarize(tracer.path))
                continue
            result = agent.run(task, history)
            history = result.messages
            print(f"\n\033[1magent>\033[0m {result.text}\n\033[90m({result.stop}, {result.turns} turns, ${result.cost_usd:.4f})\033[0m")
    except KeyboardInterrupt:
        print()
    finally:
        for c in clients:
            c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
