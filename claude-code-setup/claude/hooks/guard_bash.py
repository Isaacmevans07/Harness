#!/usr/bin/env python3
"""Claude Code PreToolUse hook: veto dangerous shell commands BEFORE they run.

Claude Code pipes a JSON description of the pending tool call to stdin, e.g.
  {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "rm -rf build"}, ...}
We answer on stdout with a JSON decision, or exit 0 silently to let the
normal permission flow continue. Hooks are deterministic code: unlike an
instruction in CLAUDE.md, the model cannot talk its way past them.

Same idea as `before_tool` in python/harness/agent.py.
On Windows, change "python3" to "python" (or "py") in .claude/settings.json.
"""

import json
import re
import sys

RULES = [
    (r"\brm\s+-[a-zA-Z]*r[a-zA-Z]*f", "recursive force delete"),
    (r"\b(curl|wget)\b[^|]*\|\s*(ba|z)?sh", "piping a download into a shell"),
    (r"(^|\s)(cat|less|more|head|tail|cp|scp)\s+[^|;]*\.env\b", "reading a .env secrets file"),
    (r"~/\.ssh|id_rsa|\.aws/credentials", "touching credentials"),
    (r"\bgit\s+push\b.*(--force|-f\b)", "force push"),
    (r"\bsudo\b", "sudo"),
]

event = json.load(sys.stdin)
command = (event.get("tool_input") or {}).get("command", "")

for pattern, why in RULES:
    if re.search(pattern, command):
        json.dump(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": f"Blocked by project hook ({why}). Ask the user to run it themselves if it's really needed.",
                }
            },
            sys.stdout,
        )
        sys.exit(0)

sys.exit(0)  # no opinion: normal permission rules apply
