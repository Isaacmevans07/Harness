"""An MCP server written from scratch: no SDK, standard library only (~120 lines).

Run it:   python mcp_servers/tiny_server.py
Use it from Claude Code:
          claude mcp add tiny -- python /full/path/to/mcp_servers/tiny_server.py

It exposes two tools (a points-to-dollars calculator and a unit converter) and
speaks BOTH protocol eras so any client can use it:
  * modern 2026-07-28: per-request _meta, `server/discover`
  * legacy 2025-11-25: `initialize` handshake
Reading this next to harness/mcp_client.py shows you both ends of the wire.

stdio rules that bite beginners:
  * stdout is ONLY for protocol messages. A stray print() corrupts the stream.
    Log to stderr instead (we use log() below).
  * One JSON object per line, no embedded newlines (json.dumps never adds them).
  * Exit when stdin closes - that is how clients shut you down.
"""

from __future__ import annotations

import json
import sys
from typing import Any

SUPPORTED = ["2026-07-28", "2025-11-25"]
SERVER_INFO = {"name": "tiny-course-server", "version": "0.1.0"}


def log(*a: Any) -> None:
    print(*a, file=sys.stderr, flush=True)


# ----------------------------------------------------------------- tools

def points_value(points: int, cents_per_point: float = 1.5) -> str:
    dollars = points * cents_per_point / 100
    return f"{points:,} points at {cents_per_point} c/pt is worth about ${dollars:,.2f}"


def convert_km_miles(value: float, to: str = "miles") -> str:
    return f"{value * 0.621371:.2f} miles" if to == "miles" else f"{value / 0.621371:.2f} km"


TOOLS = {
    "points_value": {
        "fn": points_value,
        "description": "Estimate the cash value of frequent flyer points at a given cents-per-point rate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "points": {"type": "integer", "description": "Number of points"},
                "cents_per_point": {"type": "number", "description": "Valuation in cents per point (default 1.5)"},
            },
            "required": ["points"],
        },
        "annotations": {"readOnlyHint": True},
    },
    "convert_km_miles": {
        "fn": convert_km_miles,
        "description": "Convert a distance between kilometres and miles.",
        "inputSchema": {
            "type": "object",
            "properties": {"value": {"type": "number"}, "to": {"type": "string", "enum": ["miles", "km"]}},
            "required": ["value"],
        },
        "annotations": {"readOnlyHint": True},
    },
}


# ----------------------------------------------------------------- protocol

def handle(msg: dict[str, Any], state: dict[str, Any]) -> dict[str, Any] | None:
    method, params, req_id = msg.get("method"), msg.get("params") or {}, msg.get("id")
    if req_id is None:  # a notification (e.g. notifications/initialized): never reply
        return None

    def ok(result: dict[str, Any]) -> dict[str, Any]:
        if state.get("era") != "legacy":
            result = {"resultType": "complete", **result}
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def err(code: int, message: str, data: Any = None) -> dict[str, Any]:
        e: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            e["data"] = data
        return {"jsonrpc": "2.0", "id": req_id, "error": e}

    if method == "initialize":  # legacy client
        state["era"] = "legacy"
        return {"jsonrpc": "2.0", "id": req_id, "result": {
            "protocolVersion": "2025-11-25", "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO}}

    if state.get("era") != "legacy":
        version = (params.get("_meta") or {}).get("io.modelcontextprotocol/protocolVersion")
        if version not in SUPPORTED:
            return err(-32022, "Unsupported protocol version", {"supported": SUPPORTED[:1], "requested": version})

    if method == "server/discover":
        return ok({"supportedVersions": SUPPORTED[:1], "capabilities": {"tools": {}},
                   "_meta": {"io.modelcontextprotocol/serverInfo": SERVER_INFO},
                   "instructions": "Small demo utilities for the course."})
    if method == "tools/list":
        return ok({"tools": [{"name": n, "description": t["description"], "inputSchema": t["inputSchema"],
                              "annotations": t["annotations"]} for n, t in TOOLS.items()]})
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in TOOLS:
            return err(-32602, f"Unknown tool: {name}")  # protocol error: the request itself is wrong
        try:
            text = TOOLS[name]["fn"](**args)
            return ok({"content": [{"type": "text", "text": text}], "isError": False})
        except Exception as e:  # tool execution error: reported IN the result so the model can fix it
            return ok({"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True})
    if method == "ping":
        return ok({})
    return err(-32601, f"Method not found: {method}")


def main() -> None:
    state: dict[str, Any] = {}
    log("tiny-course-server ready")
    for line in sys.stdin:  # ends when the client closes stdin
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            sys.stdout.flush()
            continue
        reply = handle(msg, state)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
