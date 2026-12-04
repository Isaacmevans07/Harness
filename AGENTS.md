# Agent instructions for this repository

This file follows the AGENTS.md convention, which many coding agents read (Codex, Cursor, Gemini/Antigravity, OpenCode, Aider and others). `CLAUDE.md` imports it, so Claude Code reads it too. Keep it short: every line is loaded into the context of every session.

## What this repo is
Course code for "AI Harnesses and Agents: The Complete Course". A from-scratch agent harness in Python (`python/harness`), TypeScript examples (`typescript/src`), MCP servers, and two capstone projects (`capstones/`). It is a learning repo: clarity beats cleverness, and comments explain *why*.

## Commands
- Python tests: `cd python && uv run pytest -q` (must pass before you say you're done)
- One test file: `cd python && uv run pytest -q tests/test_agent_loop.py`
- TypeScript type-check: `cd typescript && npm run typecheck`
- Capstone tests: `cd capstones/reward-flights && uv run pytest -q` (same for property-finder)

## Conventions
- Python 3.11+, full type hints, Google-style docstrings (tool schemas are generated from them).
- New harness behaviour needs a test using `FakeProvider` (no network, no API keys in tests).
- Tools that write, delete, spend or send must use `requires_approval=True`.
- Never read, print or commit `.env` files or API keys. Never hard-code keys.
- Don't add dependencies to the core harness (it needs only `httpx`); use optional extras.

## Don't
- Don't scrape sites whose terms forbid it, bypass bot detection, or automate logins with stored passwords (see chapter 13).
- Don't change public function names in `harness/` without updating the examples and tests that use them.
