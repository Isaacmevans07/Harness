#!/usr/bin/env python3
"""Claude Code PostToolUse hook: after Claude edits a .py file, syntax-check it.

If the file doesn't compile we exit with code 2 and print the error to
stderr. For PostToolUse, exit code 2 sends stderr back to Claude as feedback,
so it immediately sees "SyntaxError on line 12" and fixes it - an automatic,
deterministic feedback loop that costs no tokens unless something is wrong.
"""

import json
import py_compile
import sys

event = json.load(sys.stdin)
path = (event.get("tool_input") or {}).get("file_path", "")
if not path.endswith(".py"):
    sys.exit(0)
try:
    py_compile.compile(path, doraise=True)
except py_compile.PyCompileError as e:
    print(f"Python syntax error after your edit:\n{e.msg}", file=sys.stderr)
    sys.exit(2)
sys.exit(0)
