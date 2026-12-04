# Windows (PowerShell) version of install.sh. Run from the repo root:
#   powershell -ExecutionPolicy Bypass -File claude-code-setup\install.ps1
# Afterwards, change "python3" to "python" in .claude\settings.json and .mcp.json.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
New-Item -ItemType Directory -Force -Path .claude, .vscode | Out-Null
Copy-Item -Recurse -Force claude-code-setup\claude\* .claude\
Copy-Item -Force claude-code-setup\mcp.json .mcp.json
Copy-Item -Force claude-code-setup\vscode\extensions.json .vscode\extensions.json
Write-Host "Installed .claude\, .mcp.json and .vscode\. Start Claude Code here with: claude"
