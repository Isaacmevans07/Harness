"""An MCP server built with the OFFICIAL Python SDK (mcp v2, `MCPServer`).

Compare with tiny_server.py: the SDK generates the JSON schema from your type
hints and docstrings, handles both protocol eras, pagination, errors, and the
HTTP transport - you just write functions.

Install:  uv sync --extra mcp
Inspect:  uv run mcp dev mcp_servers/notes_server.py      (opens the MCP Inspector)
Claude Code:
          claude mcp add notes -- uv run --directory /full/path/to/python mcp_servers/notes_server.py

NOTE (v1 vs v2): older tutorials write `from mcp.server.fastmcp import FastMCP`.
In mcp 2.x that class is MCPServer. Same idea, new name.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from mcp.server import MCPServer

STORE = Path(os.environ.get("NOTES_FILE", Path.home() / ".agent-course" / "notes.json"))
mcp = MCPServer("notes", instructions="A tiny personal notes store. Search before adding duplicates.")


def _load() -> list[dict]:
    if not STORE.exists():
        return []
    return json.loads(STORE.read_text(encoding="utf-8"))


def _save(notes: list[dict]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(notes, indent=2), encoding="utf-8")


@mcp.tool()
def add_note(title: str, body: str, tags: list[str] | None = None) -> dict:
    """Save a note.

    Args:
        title: Short title.
        body: The note text.
        tags: Optional tags for grouping, e.g. ["travel"].
    """
    notes = _load()
    note = {"id": len(notes) + 1, "title": title, "body": body, "tags": tags or [], "created": time.time()}
    notes.append(note)
    _save(notes)
    return {"saved": note["id"]}


@mcp.tool()
def search_notes(query: str, limit: int = 5) -> list[dict]:
    """Find notes whose title, body or tags contain all the query words (case-insensitive).

    Args:
        query: Words to look for.
        limit: Maximum results.
    """
    words = query.lower().split()
    hits = []
    for n in _load():
        hay = f"{n['title']} {n['body']} {' '.join(n['tags'])}".lower()
        if all(w in hay for w in words):
            hits.append({"id": n["id"], "title": n["title"], "body": n["body"][:300]})
    return hits[:limit]


@mcp.resource("notes://{note_id}")
def get_note(note_id: str) -> str:
    """A single note as a resource (resources are data the HOST can attach; tools are actions the MODEL calls)."""
    for n in _load():
        if str(n["id"]) == note_id:
            return f"# {n['title']}\n\n{n['body']}"
    raise ValueError(f"no note {note_id}")


if __name__ == "__main__":
    mcp.run()  # stdio by default; mcp.run("streamable-http") serves it over HTTP instead
