# One-time Claude Code setup for QAForge (Windows PowerShell).
# Run from the project root:  powershell -ExecutionPolicy Bypass -File scripts\setup_claude_code.ps1
Set-Location (Join-Path $PSScriptRoot "..")
function Say($m)  { Write-Host "`n$m" -ForegroundColor Cyan }
function Warn($m) { Write-Host "! $m" -ForegroundColor Yellow }

Say "1/4  Checking tools"
foreach ($t in "node","npm","npx","git") {
  if (Get-Command $t -ErrorAction SilentlyContinue) { Write-Host "ok  $t" } else { Warn "$t not found - install Node.js 20+ and Git first" }
}
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) {
  Warn "Claude Code CLI not found. Install it with:  npm install -g @anthropic-ai/claude-code   (then run this script again)"
  exit 1
}

Say "2/4  shadcn MCP server"
$list = (claude mcp list 2>$null) -join "`n"
if ($list -match "shadcn") { Write-Host "already added" }
else { claude mcp add shadcn -- npx shadcn@latest mcp; if ($LASTEXITCODE -ne 0) { Warn "could not add it; Claude Code will still offer the one in .mcp.json" } }

Say "3/4  shadcn skill"
npx --yes skills add shadcn/ui
if ($LASTEXITCODE -ne 0) { Warn "could not install the skill; retry later:  npx skills add shadcn/ui" }

Say "4/4  Dependencies"
if (-not (Test-Path frontend\node_modules)) { Push-Location frontend; npm install; Pop-Location }
$py = (Get-Command python -ErrorAction SilentlyContinue)
if ($py) { python -m pip install -r backend\requirements.txt | Out-Null; Write-Host "ok  backend requirements" } else { Warn "Python 3.12+ not found" }

Say "Done. Start Claude Code with:  claude"
Write-Host "First prompt to paste: see docs\CLAUDE_CODE_START.md"
