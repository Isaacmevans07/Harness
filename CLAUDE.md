@AGENTS.md

## Claude Code specifics
(These paths exist after running `bash claude-code-setup/install.sh`.)
- Project subagents live in `.claude/agents/` (code-reviewer, web-researcher); skills in `.claude/skills/` (`/new-tool`, `/explain-trace`).
- Hooks in `.claude/settings.json` block dangerous Bash commands and syntax-check Python after every edit. If a hook blocks something, don't try to work around it; ask the user.
- Project MCP servers are declared in `.mcp.json` (tiny, property-tools, playwright). Claude Code asks the user to approve them the first time.
- The user is a CS student (strong C/C++/Java, intermediate). When you change code, explain the reasoning and flag edge cases briefly.
- Prefer `haiku` subagents for searching and reading; keep the main session for decisions, to save Pro plan usage.
