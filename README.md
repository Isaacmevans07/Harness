# AI Harnesses and Agents: course code

Code for the course doc **"AI Harnesses and Agents: The Complete Course"**. Read a chapter, then run its code here.

> **First, move this folder out of OneDrive.** It's currently inside a OneDrive-synced folder. `uv sync` and `npm install` create thousands of small files (`.venv`, `node_modules`) that OneDrive will try to upload, lock and sometimes corrupt. Put the project in `~/Developer/agent-harness-course` (or `C:\dev` on Windows) and sync it with **git + GitHub** instead.

## Layout
| Path | What it is | Chapters |
|---|---|---|
| `python/harness/` | A from-scratch agent harness: providers, tools, agent loop, context management, tracing, MCP client, multi-agent | 03-09, 12 |
| `python/examples/` | Numbered, runnable examples from raw HTTP to multi-agent | 03-10 |
| `python/mcp_servers/` | An MCP server written from scratch, and one built with the official SDK | 06 |
| `python/tests/` | 50+ tests using a fake model (no API keys needed) | 12 |
| `typescript/src/` | Agent loop in TS, an MCP server (official v2 SDK), Playwright snapshots, Claude Agent SDK | 04-07 |
| `claude-code-setup/`, `CLAUDE.md`, `AGENTS.md` | A working Claude Code setup: hooks, subagents, skills, project MCP servers. Run `bash claude-code-setup/install.sh` once to put them in `.claude/` and `.mcp.json` | 07 |
| `capstones/reward-flights/` | Capstone A: Qantas Points reward-seat finder | 14 |
| `capstones/property-finder/` | Capstone B: Adelaide property finder | 15 |

## Quick start (after SETUP.md)
```bash
cp .env.example .env                      # fill in only what you use
bash claude-code-setup/install.sh         # Claude Code config -> .claude/, .mcp.json (read it first)
cd python
uv sync --all-extras                      # creates .venv and installs everything
uv run pytest -q                          # should be all green, no keys needed
uv run python examples/03_mini_agent.py   # needs Ollama running with a model pulled
uv run python -m harness.cli --model claude-cli:sonnet --tools files,shell --workspace ./sandbox
```
TypeScript:
```bash
cd typescript
npm install
npm run typecheck
npm run mini-agent -- "What is in this folder?"
```

## Model specs used everywhere
`provider:model`, for example `claude-cli:sonnet` (your Pro plan), `ollama:qwen3.5:9b` (free, local), `gemini:gemini-3.8-flash` (free tier), `openrouter:openrouter/free` (free tier), `anthropic:claude-haiku-5-5` (cheapest paid Claude). Join several with commas for a fallback chain. See `python/harness/providers/__init__.py`.
