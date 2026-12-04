"""Use your Claude Pro subscription as a model backend via `claude -p`.

HOW IT WORKS
`claude -p` is Claude Code's documented non-interactive ("headless") mode. We
run it as a subprocess, hand it the rendered conversation on stdin, switch off
all of Claude Code's own tools (`--tools ""`), replace its system prompt with
ours, and read back JSON. Our harness then parses the reply with the
prompted-tool-calling protocol and runs OUR tools. Claude Code becomes "just a
model" from the harness's point of view.

WHAT IT COSTS
When you are signed in with your Pro plan (run `claude` once and /login), these
calls draw on your Pro usage limits - the same pool as chatting and interactive
Claude Code - not on pay-as-you-go API credit. Check claude.ai/settings/usage
or /usage inside Claude Code to see where you are.

RULES OF THE ROAD (read chapter 07)
  * Personal use only. Anthropic's terms say subscription (OAuth) login is for
    ordinary individual use; do not build a product that runs other people's
    requests through YOUR subscription, and never extract the OAuth token to
    call the API directly.
  * If ANTHROPIC_API_KEY is set in your environment, Claude Code uses the API
    key (pay per token) instead of your subscription. We remove it from the
    child process's environment so the Pro login is used.
  * Each call starts a fresh Claude Code process (~1-3 s overhead). Fine for
    agents that think hard per step; wasteful for 1000 tiny calls.
  * We run it in an empty temp directory so it does not pick up a CLAUDE.md,
    hooks or .mcp.json from whatever folder you happen to be in.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from typing import Any

from ..messages import Message, ToolSpec
from .base import ModelResponse, ProviderError, Usage
from .prompted import parse_reply, render_tool_protocol, render_transcript


class ClaudeCLIProvider:
    name = "claude-cli"

    def __init__(
        self,
        model: str = "sonnet",
        *,
        claude_bin: str | None = None,
        timeout: float = 600.0,
        keep_api_key: bool = False,
        extra_args: list[str] | None = None,
    ):
        self.model = model  # an alias like "sonnet", "opus", "haiku", or a full model id
        self.claude_bin = claude_bin or shutil.which("claude") or "claude"
        self.timeout = timeout
        self.keep_api_key = keep_api_key
        self.extra_args = extra_args or []
        self.last_cost_usd: float | None = None  # Claude Code's own estimate (not billed on Pro)

    def build_command(self, system: str, tools: list[ToolSpec]) -> list[str]:
        full_system = (system + "\n\n" if system else "") + render_tool_protocol(tools)
        return [
            self.claude_bin,
            "-p",
            "--output-format", "json",
            "--model", self.model,
            "--system-prompt", full_system,
            "--tools", "",                      # disable ALL built-in tools (Read, Bash, ...)
            "--disallowedTools", "mcp__*",      # ...and any MCP tools from your user config
            "--strict-mcp-config",              # ignore .mcp.json / ~/.claude.json servers
            "--no-session-persistence",         # don't litter ~/.claude with transcripts
            "--max-turns", "1",
            *self.extra_args,
        ]

    def complete(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec],
        max_tokens: int = 4096,  # not controllable via the CLI; kept for interface compatibility
        temperature: float | None = None,
    ) -> ModelResponse:
        cmd = self.build_command(system, tools)
        prompt = render_transcript(messages)
        env = dict(os.environ)
        if not self.keep_api_key:
            env.pop("ANTHROPIC_API_KEY", None)
        with tempfile.TemporaryDirectory(prefix="claude-cli-") as cwd:
            try:
                proc = subprocess.run(
                    cmd, input=prompt, capture_output=True, text=True, timeout=self.timeout, cwd=cwd, env=env
                )
            except FileNotFoundError as e:
                raise ProviderError(
                    "`claude` not found. Install Claude Code (chapter 02) and run `claude` once to log in.",
                    retryable=True,  # lets a fallback chain move on to the next provider
                ) from e
            except subprocess.TimeoutExpired as e:
                raise ProviderError(f"claude -p timed out after {self.timeout}s", retryable=True) from e

        data = self._parse_stdout(proc.stdout, proc.stderr, proc.returncode)
        text = data.get("result") or ""
        u = data.get("usage") or {}
        usage = Usage(
            input_tokens=u.get("input_tokens", 0) or 0,
            output_tokens=u.get("output_tokens", 0) or 0,
            cache_read_tokens=u.get("cache_read_input_tokens", 0) or 0,
            cache_write_tokens=u.get("cache_creation_input_tokens", 0) or 0,
        )
        self.last_cost_usd = data.get("total_cost_usd")
        content = parse_reply(text)
        stop = "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"
        return ModelResponse(content=content, stop_reason=stop, usage=usage, model=f"claude-cli/{self.model}", raw=data)

    @staticmethod
    def _parse_stdout(stdout: str, stderr: str, code: int) -> dict[str, Any]:
        try:
            data = json.loads(stdout)
        except json.JSONDecodeError:
            raise ProviderError(f"claude -p returned non-JSON (exit {code}). stderr: {stderr[-800:]} stdout: {stdout[-800:]}")
        if isinstance(data, list):  # defensive: some versions/modes emit an array of events
            results = [d for d in data if isinstance(d, dict) and d.get("type") == "result"]
            data = results[-1] if results else {}
        if data.get("is_error") or (code != 0 and not data.get("result")):
            msg = str(data.get("result") or stderr or "unknown error")[:800]
            low = msg.lower()
            retryable = any(k in low for k in ("rate limit", "overloaded", "usage limit", "429", "529"))
            raise ProviderError(f"claude -p failed: {msg}", retryable=retryable)
        return data
