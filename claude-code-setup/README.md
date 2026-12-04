# Claude Code setup for this repo

These files configure Claude Code for the course repo. They're stored here (without the leading dots) because they were delivered by a remote tool that isn't allowed to write `.claude/` or `.mcp.json` directly. That safety rule is a good one: those files can run code on your machine.

Install them once (after reading them):

```bash
bash claude-code-setup/install.sh                                         # macOS / Linux / WSL
powershell -ExecutionPolicy Bypass -File claude-code-setup\install.ps1    # Windows
```

| Source | Installed as | What it does |
|---|---|---|
| `claude/settings.json` | `.claude/settings.json` | Permission allow/deny rules + two hooks |
| `claude/hooks/guard_bash.py` | `.claude/hooks/` | PreToolUse hook: blocks dangerous shell commands |
| `claude/hooks/check_python_syntax.py` | `.claude/hooks/` | PostToolUse hook: syntax-checks Python after every edit |
| `claude/agents/*.md` | `.claude/agents/` | Subagents: `code-reviewer`, `web-researcher` |
| `claude/skills/*/SKILL.md` | `.claude/skills/` | Skills: `/new-tool`, `/explain-trace` |
| `mcp.json` | `.mcp.json` | Project MCP servers: tiny (Python), property-tools (TS), Playwright |
| `vscode/extensions.json` | `.vscode/extensions.json` | Recommended VS Code extensions |
