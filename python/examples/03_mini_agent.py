"""03 - A complete coding-capable agent in ~70 lines, standard library + httpx only. (Chapter 04)

This is the whole idea of an agent harness on one screen. Everything in the
`harness/` package is this loop plus safety, structure and observability.

    uv run python examples/03_mini_agent.py "What does examples/02_tool_calling_by_hand.py do?"

Talks OpenAI-compatible Chat Completions to Ollama by default (free).
Point it elsewhere with BASE_URL / MODEL / API_KEY env vars, e.g. OpenRouter.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx

BASE_URL = os.environ.get("BASE_URL", "http://localhost:11434/v1")
MODEL = os.environ.get("MODEL", "qwen3.5:9b")
API_KEY = os.environ.get("API_KEY", "")
ROOT = Path.cwd().resolve()


# ---- 1. tools: plain functions ...
def list_files(path: str = ".") -> str:
    skip = lambda p: any(part.startswith(".") or part in ("node_modules", "__pycache__") for part in p.relative_to(ROOT).parts)  # noqa: E731
    return "\n".join(sorted(str(p.relative_to(ROOT)) for p in (ROOT / path).rglob("*") if not skip(p)))[:4000]


def read_file(path: str) -> str:
    p = (ROOT / path).resolve()
    assert ROOT in p.parents, "path must stay inside the project"  # tiny jail
    return p.read_text(encoding="utf-8")[:8000]


def run_python(code: str) -> str:
    if input(f"\nRun this Python?\n{code}\n[y/N] ").lower() != "y":  # human in the loop
        return "User declined."
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    return f"exit {r.returncode}\n{r.stdout}{r.stderr}"[:4000]


FUNCS = {"list_files": list_files, "read_file": read_file, "run_python": run_python}

# ---- 2. ... plus descriptions the model can read
TOOLS = [
    {"type": "function", "function": {"name": "list_files", "description": "List files under a folder of the project.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a text file of the project.",
     "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "run_python", "description": "Run a short Python snippet and get its output.",
     "parameters": {"type": "object", "properties": {"code": {"type": "string"}}, "required": ["code"]}}},
]


def chat(messages):
    r = httpx.post(f"{BASE_URL}/chat/completions", json={"model": MODEL, "messages": messages, "tools": TOOLS},
                   headers={"authorization": f"Bearer {API_KEY}"} if API_KEY else {}, timeout=300)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]


# ---- 3. the loop
def run(task: str, max_turns: int = 15) -> str:
    messages = [{"role": "system", "content": "You are a helpful coding agent. Use tools to look before you answer."},
                {"role": "user", "content": task}]
    for _ in range(max_turns):  # ALWAYS bound the loop
        msg = chat(messages)
        messages.append(msg)  # keep the assistant turn exactly as returned
        if not msg.get("tool_calls"):
            return msg.get("content") or ""
        for call in msg["tool_calls"]:
            name, args = call["function"]["name"], {}
            try:
                args = json.loads(call["function"]["arguments"] or "{}")
                result = FUNCS[name](**args)
            except Exception as e:  # errors are information: give them back to the model
                result = f"ERROR {type(e).__name__}: {e}"
            print(f"  -> {name}({args}) -> {str(result)[:80]!r}")
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": str(result)})
    return "Stopped: too many turns."


if __name__ == "__main__":
    print(run(" ".join(sys.argv[1:]) or "List the files in this project and summarise what it is."))
