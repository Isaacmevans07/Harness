import importlib.util
import sys
import textwrap
from pathlib import Path

import pytest

from harness import Agent, ToolRegistry
from harness.mcp_client import StdioMCPClient
from harness.providers.fake import FakeProvider, call, say

SERVERS = Path(__file__).resolve().parents[1] / "mcp_servers"


def test_tiny_server_modern_era():
    with StdioMCPClient([sys.executable, str(SERVERS / "tiny_server.py")]) as c:
        assert c.era == "modern" and c.version == "2026-07-28"
        assert c.server_info["name"] == "tiny-course-server"
        names = [t["name"] for t in c.list_tools()]
        assert names == ["points_value", "convert_km_miles"]
        out = c.call_tool("points_value", {"points": 100000, "cents_per_point": 2})
        assert not out.is_error and "$2,000.00" in out.content
        err = c.call_tool("points_value", {"pts": 1})
        assert err.is_error and "TypeError" in err.content


def test_legacy_server_fallback(tmp_path):
    legacy = tmp_path / "legacy.py"
    legacy.write_text(textwrap.dedent('''
        import json, sys
        ready = False
        for line in sys.stdin:
            m = json.loads(line)
            if "id" not in m:
                continue
            if m["method"] == "initialize":
                ready = True
                r = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}}, "serverInfo": {"name": "old", "version": "1"}}
            elif not ready:
                print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "not initialized"}}), flush=True)
                continue
            elif m["method"] == "tools/list":
                r = {"tools": [{"name": "hello", "description": "hi", "inputSchema": {"type": "object"}}]}
            elif m["method"] == "tools/call":
                r = {"content": [{"type": "text", "text": "hello from 2025"}]}
            print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
    '''))
    with StdioMCPClient([sys.executable, str(legacy)]) as c:
        assert c.era == "legacy" and c.server_info["name"] == "old"
        assert c.call_tool("hello", {}).content == "hello from 2025"


def test_mcp_tools_inside_agent():
    with StdioMCPClient([sys.executable, str(SERVERS / "tiny_server.py")]) as c:
        reg = ToolRegistry().add(*c.as_tools("tiny"))
        assert reg.get("tiny__points_value").parallel_safe  # from readOnlyHint
        fake = FakeProvider([call("tiny__points_value", {"points": 50000}), say("worth ~$750")])
        Agent(fake, reg).run("value of 50k points?")
        assert "$750.00" in fake.requests[1]["messages"][2]["content"][0]["content"]


@pytest.mark.skipif(importlib.util.find_spec("mcp") is None, reason="official mcp SDK not installed (uv sync --extra mcp)")
def test_official_sdk_server(tmp_path):
    env = {"NOTES_FILE": str(tmp_path / "notes.json")}
    with StdioMCPClient([sys.executable, str(SERVERS / "notes_server.py")], env=env) as c:
        assert c.era == "modern"
        tools = {t["name"]: t for t in c.list_tools()}
        assert set(tools) == {"add_note", "search_notes"}
        assert tools["add_note"]["inputSchema"]["required"] == ["title", "body"]
        assert not c.call_tool("add_note", {"title": "Tokyo", "body": "Business class in May", "tags": ["travel"]}).is_error
        assert "Business class" in c.call_tool("search_notes", {"query": "tokyo"}).content
