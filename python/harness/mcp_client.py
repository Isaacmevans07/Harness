"""A from-scratch MCP client for the stdio transport (no SDK).

MCP (Model Context Protocol) is JSON-RPC 2.0 messages, one per line, over a
child process's stdin/stdout. Writing the client yourself takes ~200 lines and
removes all the mystery. This client is "dual-era":

  MODERN (spec 2026-07-28): no handshake. Every request carries its protocol
  version, client identity and capabilities in params._meta. We probe with
  `server/discover` first.

  LEGACY (spec 2025-11-25 and earlier): an `initialize` request + an
  `notifications/initialized` notification establish a session, then plain
  requests follow. If the discover probe fails with anything other than a
  recognised modern error, we fall back to this.

Then it is just: tools/list -> show the tools to the model -> tools/call when
the model asks -> pass the result back. That is ALL an MCP "host" does.
"""

from __future__ import annotations

import itertools
import json
import os
import queue
import re
import subprocess
import threading
from typing import Any

from .tools import Tool, ToolOutcome

MODERN_VERSION = "2026-07-28"
LEGACY_VERSION = "2025-11-25"
UNSUPPORTED_VERSION = -32022


class MCPError(Exception):
    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(f"MCP error {code}: {message}")
        self.code, self.data = code, data


class StdioMCPClient:
    def __init__(
        self,
        command: list[str],
        *,
        env: dict[str, str] | None = None,
        cwd: str | None = None,
        client_name: str = "agent-harness-course",
        client_version: str = "0.1.0",
        timeout: float = 30.0,
        probe_timeout: float = 5.0,
    ):
        self.command = command
        self.env = {**os.environ, **(env or {})}
        self.cwd = cwd
        self.client_info = {"name": client_name, "version": client_version}
        self.timeout = timeout
        self.probe_timeout = probe_timeout
        self.era: str | None = None  # "modern" | "legacy"
        self.version: str | None = None
        self.server_info: dict[str, Any] = {}
        self.instructions: str = ""
        self.stderr_lines: list[str] = []
        self._ids = itertools.count(1)
        self._pending: dict[int, queue.Queue] = {}
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None

    # ------------------------------------------------------------ process
    def start(self) -> "StdioMCPClient":
        self._proc = subprocess.Popen(
            self.command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,  # line buffered: each JSON message is one line
            env=self.env,
            cwd=self.cwd,
        )
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        return self

    def _read_stdout(self) -> None:
        assert self._proc and self._proc.stdout
        for line in self._proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                self.stderr_lines.append(f"[non-JSON on stdout] {line[:200]}")
                continue
            # Responses have an id we are waiting for; notifications (progress, logs) have none.
            if "id" in msg and ("result" in msg or "error" in msg):
                with self._lock:
                    q = self._pending.pop(msg["id"], None)
                if q:
                    q.put(msg)

    def _read_stderr(self) -> None:
        assert self._proc and self._proc.stderr
        for line in self._proc.stderr:  # servers log here; it is NOT an error channel
            self.stderr_lines.append(line.rstrip())
            del self.stderr_lines[:-200]

    def _send(self, msg: dict[str, Any]) -> None:
        if not self._proc or not self._proc.stdin or self._proc.poll() is not None:
            raise MCPError(-1, f"server process is not running. stderr tail: {self.stderr_lines[-5:]}")
        self._proc.stdin.write(json.dumps(msg) + "\n")
        self._proc.stdin.flush()

    def _meta(self) -> dict[str, Any]:
        return {
            "io.modelcontextprotocol/protocolVersion": self.version or MODERN_VERSION,
            "io.modelcontextprotocol/clientInfo": self.client_info,
            "io.modelcontextprotocol/clientCapabilities": {},
        }

    def request(self, method: str, params: dict[str, Any] | None = None, *, timeout: float | None = None) -> Any:
        params = dict(params or {})
        if self.era != "legacy":
            params["_meta"] = {**self._meta(), **params.get("_meta", {})}
        req_id = next(self._ids)
        q: queue.Queue = queue.Queue(maxsize=1)
        with self._lock:
            self._pending[req_id] = q
        self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params})
        try:
            msg = q.get(timeout=timeout or self.timeout)
        except queue.Empty:
            with self._lock:
                self._pending.pop(req_id, None)
            # Tell the server we gave up so it can stop working on it.
            try:
                self._send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": req_id, "reason": "timeout"}})
            except MCPError:
                pass
            raise TimeoutError(f"{method} timed out")
        if "error" in msg:
            e = msg["error"]
            raise MCPError(e.get("code", 0), e.get("message", ""), e.get("data"))
        return msg["result"]

    # ------------------------------------------------------------ lifecycle
    def connect(self) -> "StdioMCPClient":
        if self._proc is None:
            self.start()
        self.version = MODERN_VERSION
        try:
            res = self.request("server/discover", timeout=self.probe_timeout)
            supported = res.get("supportedVersions") or [MODERN_VERSION]
            self.version = MODERN_VERSION if MODERN_VERSION in supported else supported[0]
            self.era = "modern"
            self.server_info = (res.get("_meta") or {}).get("io.modelcontextprotocol/serverInfo", {})
            self.instructions = res.get("instructions", "")
            return self
        except MCPError as e:
            if e.code == UNSUPPORTED_VERSION and isinstance(e.data, dict) and e.data.get("supported"):
                # Modern server, different version: retry with one it supports. Do NOT fall back.
                self.version, self.era = e.data["supported"][0], "modern"
                return self
        except TimeoutError:
            pass
        # ---- legacy handshake
        self.era, self.version = "legacy", LEGACY_VERSION
        res = self.request(
            "initialize",
            {"protocolVersion": LEGACY_VERSION, "capabilities": {}, "clientInfo": self.client_info},
        )
        self.version = res.get("protocolVersion", LEGACY_VERSION)
        self.server_info = res.get("serverInfo", {})
        self.instructions = res.get("instructions", "")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def close(self) -> None:
        if not self._proc:
            return
        try:
            if self._proc.stdin:
                self._proc.stdin.close()  # the graceful shutdown signal for stdio servers
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None

    def __enter__(self) -> "StdioMCPClient":
        return self.connect()

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ------------------------------------------------------------ tools
    def list_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        cursor = None
        while True:
            res = self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(res.get("tools", []))
            cursor = res.get("nextCursor")
            if not cursor:
                return tools

    def call_tool(self, name: str, arguments: dict[str, Any]) -> ToolOutcome:
        res = self.request("tools/call", {"name": name, "arguments": arguments})
        if res.get("resultType") == "input_required":
            # Multi Round-Trip Request (e.g. the server wants the user to confirm or fill a form).
            # A full host would show res["inputRequests"] to the human. We decline politely.
            return ToolOutcome("The tool asked for interactive input, which this harness doesn't support.", True)
        parts: list[str] = []
        for c in res.get("content", []):
            if c.get("type") == "text":
                parts.append(c["text"])
            elif c.get("type") == "resource":
                parts.append(c.get("resource", {}).get("text", f"[resource {c.get('resource', {}).get('uri')}]"))
            elif c.get("type") == "resource_link":
                parts.append(f"[link] {c.get('name')}: {c.get('uri')}")
            else:
                parts.append(f"[{c.get('type')} content omitted]")
        if not parts and "structuredContent" in res:
            parts.append(json.dumps(res["structuredContent"]))
        return ToolOutcome("\n".join(parts) or "(no content)", bool(res.get("isError")))

    def as_tools(self, prefix: str, *, requires_approval: bool = False) -> list[Tool]:
        """Expose every server tool as a harness Tool named <prefix>__<tool>.

        Prefixing avoids collisions when several servers each have e.g. `search`
        (Claude Code does the same: mcp__<server>__<tool>)."""
        out = []
        for t in self.list_tools():
            ann = t.get("annotations") or {}
            out.append(
                Tool(
                    # MCP allows dots in tool names; model APIs don't. Sanitise.
                    name=re.sub(r"[^A-Za-z0-9_-]", "_", f"{prefix}__{t['name']}")[:64],
                    description=(t.get("description") or t["name"])[:2000],
                    input_schema=t.get("inputSchema") or {"type": "object"},
                    fn=(lambda _n=t["name"], **kw: self.call_tool(_n, kw)),
                    # Annotations are HINTS from the server, not guarantees. Only trust
                    # readOnlyHint for parallelism from servers you trust.
                    parallel_safe=bool(ann.get("readOnlyHint")),
                    requires_approval=requires_approval or bool(ann.get("destructiveHint")),
                )
            )
        return out
