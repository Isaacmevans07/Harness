"""Tracing: write every step of every run to a JSONL file.

If you remember one thing about debugging agents: LOOK AT THE TRANSCRIPT.
Agents fail in ways that are invisible from the final answer (a tool error
silently ignored, a 40,000-token web page stuffed into context, the model
looping on the same failed command). A trace lets you replay exactly what the
model saw and did. JSONL (one JSON object per line) is the standard format:
append-only, streamable, greppable, and loadable with pandas or jq.

    jq -c 'select(.event=="tool_call") | {name, input}' runs/2026-12-04T10-00-00_ab12.jsonl
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any


class Tracer:
    def __init__(self, directory: str | Path = "runs", run_id: str | None = None):
        self.run_id = run_id or uuid.uuid4().hex[:8]
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
        self.path = self.dir / f"{stamp}_{self.run_id}.jsonl"
        self._lock = threading.Lock()  # sub-agents may write from several threads

    def write(self, event: str, **data: Any) -> None:
        record = {"ts": time.time(), "run": self.run_id, "event": event, **data}
        line = json.dumps(record, default=str, ensure_ascii=False)
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def load(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def summarize(path: str | Path) -> str:
    """One-screen summary of a trace: turns, tools used, errors, cost."""
    events = load(path)
    tools: dict[str, int] = {}
    errors = 0
    cost = 0.0
    turns = 0
    for e in events:
        if e["event"] == "model_response":
            turns += 1
            cost += e.get("cost_usd", 0.0)
        elif e["event"] == "tool_result":
            tools[e["name"]] = tools.get(e["name"], 0) + 1
            errors += bool(e.get("is_error"))
    tool_str = ", ".join(f"{k} x{v}" for k, v in sorted(tools.items(), key=lambda kv: -kv[1])) or "none"
    return f"{Path(path).name}: {turns} model calls, tools: {tool_str}, tool errors: {errors}, est. cost ${cost:.4f}"
