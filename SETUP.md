# Setup: macOS now, Windows later

Chapter 02 explains what each tool is and why you need it. This page is the copy-paste checklist. Versions move fast: if a command fails, check the tool's own install page.

## macOS (Apple Silicon)
```bash
# 1. Apple's command line tools (compilers, git)
xcode-select --install

# 2. Homebrew (package manager). You already have ~/.homebrew; check it works:
brew --version || /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# 3. Core tools
brew install git gh jq ripgrep fd uv fnm
brew install --cask visual-studio-code ollama-app docker-desktop   # Ollama app; Docker Desktop (optional, for sandboxes)

# 4. Node.js LTS via fnm (a Node version manager), then enable it in your shell
echo 'eval "$(fnm env --use-on-cd)"' >> ~/.zshrc && source ~/.zshrc
fnm install --lts && fnm default lts-latest && node -v

# 5. Python via uv (uv installs and manages Python versions itself)
uv python install 3.13

# 6. Claude Code (native installer, auto-updates), then log in with your Pro account
curl -fsSL https://claude.ai/install.sh | bash      # or: brew install --cask claude-code
claude          # type /login, choose your Claude account, then /exit
claude doctor   # health check

# 7. A free local model (pick by RAM; check "About This Mac")
ollama pull qwen3.5:9b        # 16 GB RAM
# ollama pull qwen3.5:2b      # 8 GB RAM (weak at tool use; prefer free cloud tiers)
# ollama pull gpt-oss:20b     # 24 GB+ RAM

# 8. Playwright browser for the Python and TS browser examples
cd ~/Developer/agent-harness-course/python && uv sync --all-extras && uv run playwright install chromium
cd ../typescript && npm install && npx playwright install chromium
```
Check you're not accidentally using conda's Python: you have `~/.anaconda`. Inside the project always use `uv run ...`, which uses the project's own `.venv`. If `conda` auto-activates its base env in every terminal, run `conda config --set auto_activate_base false`.

## Windows 11 (later)
Two good options. **WSL 2 is recommended** for this course: it's real Linux, so every command in the course works unchanged, and Claude Code's sandboxed Bash only works there.

### Option A: WSL 2 (recommended)
```powershell
# PowerShell as Administrator, once:
wsl --install -d Ubuntu
# reboot, open "Ubuntu" from the Start menu, create a Linux user
```
Then inside Ubuntu:
```bash
sudo apt update && sudo apt install -y build-essential git jq ripgrep fd-find unzip curl
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -fsSL https://fnm.vercel.app/install | bash && source ~/.bashrc && fnm install --lts
curl -fsSL https://claude.ai/install.sh | bash && claude
mkdir -p ~/dev && cd ~/dev && git clone <your repo> agent-harness-course
cd agent-harness-course/python && uv sync --all-extras && uv run playwright install --with-deps chromium
```
- Keep code in the Linux filesystem (`~/dev`), **not** `/mnt/c/...`: cross-filesystem access is many times slower.
- Install **Ollama for Windows** (not inside WSL) to use your GPU; from WSL reach it at `http://localhost:11434` (WSL 2 forwards localhost by default; if not, use the Windows host IP).
- VS Code: install the "WSL" extension, then run `code .` inside Ubuntu.

### Option B: native Windows
```powershell
winget install Git.Git GitHub.cli astral-sh.uv Schniz.fnm OpenJS.NodeJS.LTS Microsoft.VisualStudioCode Ollama.Ollama jqlang.jq BurntSushi.ripgrep.MSVC
irm https://claude.ai/install.ps1 | iex        # Claude Code; Git for Windows gives it a Bash tool
```
Windows gotchas this course hits:
- `python3` is usually `python` or `py` on Windows: edit the hook commands in `.claude/settings.json` and `.mcp.json`.
- Line endings: run `git config --global core.autocrlf input` so scripts keep LF endings.
- PowerShell blocks scripts by default: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- Paths: use `pathlib` in Python and `node:path` in TS (the course code already does). Never hard-code `/`.
- Windows Defender real-time scanning slows `node_modules` and `.venv` a lot; exclude your dev folder if you trust it.

## Accounts and keys (all optional except Claude Pro)
| What | Where | Cost |
|---|---|---|
| Claude Pro login for Claude Code | `claude` then `/login` | your existing plan |
| Gemini API key | aistudio.google.com | free tier for Flash models |
| OpenRouter key | openrouter.ai/keys | `:free` models free (rate-limited) |
| Groq key | console.groq.com | free tier (rate-limited) |
| Anthropic API key | platform.claude.com | pay per token, $5 minimum top-up |
| Search API (Brave / Tavily) or SearXNG in Docker | their sites | free tiers / free self-hosted |
| seats.aero Pro (Capstone A) | seats.aero | paid subscription |
| Domain developer account (Capstone B) | developer.domain.com.au | free tier on sign-up |

Put keys in `.env` (copied from `.env.example`). Never paste keys into chats, code or commits.
