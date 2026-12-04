"""A shell tool: the most powerful and most dangerous tool you can give an agent.

With a shell an agent can run tests, install packages, use git, call any CLI.
It can also delete your home folder, leak your SSH keys or run something it
read on a malicious web page (prompt injection, chapter 13).

Defence in depth, weakest to strongest:
  1. A deny-list of obviously destructive patterns (below). Easily bypassed -
     it catches accidents, not attackers.
  2. Human approval for every command (requires_approval=True, the default).
  3. A working directory jail + timeout + output limits (below).
  4. Run the whole agent in a container or VM with only the project mounted
     and no credentials (Docker / dev container / WSL / a cloud sandbox).
     This is the only one that actually contains a misbehaving agent.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from ..tools import Tool, ToolOutcome, tool

DENY_PATTERNS = [
    r"\brm\s+-[a-z]*r[a-z]*f?\s+(/|~|\$HOME|\*)(\s|$)",  # rm -rf / ~ *
    r"\bmkfs\b", r"\bdd\s+if=", r":\(\)\s*\{.*\};\s*:",  # disk wipes, fork bomb
    r"\b(curl|wget)\b[^|]*\|\s*(ba|z)?sh\b",  # pipe-to-shell
    r"\bchmod\s+-R\s+777\s+/",
    r"\b(shutdown|reboot|halt)\b",
    r"\bgit\s+push\b.*--force",
    r"~/\.ssh|id_rsa|\.aws/credentials|\.env\b",  # credential files
    r"Remove-Item\s+.*-Recurse.*-Force\s+[A-Z]:\\\\?$",  # PowerShell wipe
]


def check_command(command: str) -> str | None:
    for pat in DENY_PATTERNS:
        if re.search(pat, command, re.IGNORECASE):
            return f"command matches a blocked pattern ({pat})"
    return None


def make_shell_tool(root: str | Path, *, timeout: int = 120, needs_approval: bool = True, max_output: int = 15_000) -> Tool:
    cwd = Path(root).expanduser().resolve()
    cwd.mkdir(parents=True, exist_ok=True)

    @tool(requires_approval=needs_approval, max_output_chars=max_output)
    def run_command(command: str, timeout_seconds: int = timeout) -> ToolOutcome:
        """Run a shell command in the workspace folder and return its exit code, stdout and stderr.
        Use it for tests, builds, git and other CLIs. Commands time out; avoid interactive programs.

        Args:
            command: The command line to run (bash/zsh on macOS and Linux, cmd.exe on Windows).
            timeout_seconds: Kill the command after this many seconds.
        """
        reason = check_command(command)
        if reason:
            return ToolOutcome(f"Refused: {reason}.", True)
        env = {k: v for k, v in os.environ.items() if not re.search(r"KEY|TOKEN|SECRET|PASSWORD", k, re.I)}
        try:
            proc = subprocess.run(
                command,
                shell=True,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=min(timeout_seconds, 600),
                env=env,  # don't hand API keys to commands the model wrote
                stdin=subprocess.DEVNULL,  # an interactive prompt would hang forever otherwise
            )
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or "") if isinstance(e.stdout, str) else ""
            return ToolOutcome(f"Timed out after {timeout_seconds}s. Partial output:\n{out[-3000:]}", True)
        body = f"exit code: {proc.returncode}\n"
        if proc.stdout:
            body += f"--- stdout ---\n{proc.stdout}\n"
        if proc.stderr:
            body += f"--- stderr ---\n{proc.stderr}\n"
        return ToolOutcome(body, proc.returncode != 0)

    if sys.platform == "win32":
        run_command.description += " (Windows: commands run in cmd.exe; use PowerShell syntax via `powershell -Command ...`.)"
    return run_command
