"""Long-term memory as tools: the simplest thing that works.

Agents forget everything between runs (the API is stateless). "Memory" is
just storage the agent can write to and search later, exposed as tools.
Claude Code's CLAUDE.md files and auto-memory, ChatGPT's memory and most
"agent memory" products are variations on this.

This version stores notes as JSON lines and retrieves them by keyword overlap
(a poor man's BM25). Upgrade paths, in order of complexity:
  1. SQLite FTS5 full-text search (built into Python's sqlite3) - great default.
  2. Embeddings + vector search (sqlite-vec, Chroma, LanceDB, pgvector) for
     "find things with similar MEANING" rather than shared words.
  3. Structured memory: typed records (preferences, people, projects) with
     update/forget semantics instead of an append-only pile.
Keyword search is surprisingly competitive for personal-scale memory and is
explainable: you can see WHY a note was recalled.
"""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from collections import Counter
from pathlib import Path

from ..tools import Tool, tool

_WORD = re.compile(r"[a-z0-9]+")
STOP = set("the a an and or of to in on for is are was were be it this that with as at by from".split())


def _tokens(s: str) -> list[str]:
    return [w for w in _WORD.findall(s.lower()) if w not in STOP]


def make_memory_tools(path: str | Path) -> list[Tool]:
    store = Path(path).expanduser()
    store.parent.mkdir(parents=True, exist_ok=True)
    store.touch(exist_ok=True)

    def load() -> list[dict]:
        return [json.loads(line) for line in store.read_text(encoding="utf-8").splitlines() if line.strip()]

    @tool
    def remember(note: str, tags: str = "") -> str:
        """Save a durable fact or preference for future runs (not temporary scratch work).

        Args:
            note: One self-contained fact, e.g. "Isaac prefers aisle seats".
            tags: Optional comma-separated tags, e.g. "travel,preferences".
        """
        rec = {"id": uuid.uuid4().hex[:8], "ts": time.time(), "note": note.strip(), "tags": tags}
        with store.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        return f"Saved memory {rec['id']}."

    @tool(parallel_safe=True)
    def recall(query: str, limit: int = 5) -> str:
        """Search saved memories by keywords. Returns the best matches with their ids.

        Args:
            query: What you are looking for.
            limit: Maximum number of memories to return.
        """
        notes = load()
        if not notes:
            return "No memories saved yet."
        docs = [_tokens(n["note"] + " " + n.get("tags", "")) for n in notes]
        df = Counter(w for d in docs for w in set(d))
        q = _tokens(query)
        scored = []
        for n, d in zip(notes, docs):
            tf = Counter(d)
            # TF-IDF-ish: rare shared words count more than common ones
            s = sum((tf[w] / (len(d) or 1)) * math.log(1 + len(docs) / df[w]) for w in q if w in tf)
            if s > 0:
                scored.append((s, n))
        scored.sort(key=lambda x: -x[0])
        return "\n".join(f"[{n['id']}] {n['note']}" for _, n in scored[:limit]) or "No matching memories."

    @tool
    def forget(memory_id: str) -> str:
        """Delete a saved memory by id (use when a fact is wrong or out of date).

        Args:
            memory_id: The id shown by recall, e.g. 3fa9c2d1.
        """
        notes = load()
        kept = [n for n in notes if n["id"] != memory_id]
        if len(kept) == len(notes):
            raise KeyError(f"no memory with id {memory_id}")
        store.write_text("".join(json.dumps(n) + "\n" for n in kept), encoding="utf-8")
        return f"Forgot {memory_id}."

    return [remember, recall, forget]
