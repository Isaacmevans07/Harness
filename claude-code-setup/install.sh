#!/usr/bin/env bash
# Puts the course's Claude Code configuration where Claude Code looks for it:
#   claude-code-setup/claude/      -> .claude/        (settings + hooks, subagents, skills)
#   claude-code-setup/mcp.json     -> .mcp.json       (project MCP servers)
#   claude-code-setup/vscode/      -> .vscode/        (recommended VS Code extensions)
# Run from anywhere:  bash claude-code-setup/install.sh
# Read the files first - hooks run code on your machine (chapter 07 and 13).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .claude .vscode
cp -R claude-code-setup/claude/. .claude/
cp claude-code-setup/mcp.json .mcp.json
cp claude-code-setup/vscode/extensions.json .vscode/extensions.json
chmod +x .claude/hooks/*.py
echo "Installed .claude/, .mcp.json and .vscode/. Start Claude Code in this folder with: claude"
