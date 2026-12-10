#!/usr/bin/env bash
# One-time Claude Code setup for QAForge: adds the shadcn MCP server and the shadcn skill.
# Run from the project root:  bash scripts/setup_claude_code.sh
set -u
cd "$(dirname "$0")/.."

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[33m! %s\033[0m\n' "$*"; }

say "1/4  Checking tools"
for t in node npm npx git; do
  command -v "$t" >/dev/null 2>&1 && echo "ok  $t $($t --version 2>/dev/null | head -1)" || warn "$t not found - install Node.js 20+ and Git first"
done
if ! command -v claude >/dev/null 2>&1; then
  warn "Claude Code CLI not found. Install it with:  npm install -g @anthropic-ai/claude-code   (then run this script again)"
  exit 1
fi
echo "ok  claude $(claude --version 2>/dev/null | head -1)"

say "2/4  shadcn MCP server (lets Claude read the live component registry)"
# .mcp.json in this repo already lists it for the project; this adds it for your user as well, harmless if it exists.
if claude mcp list 2>/dev/null | grep -qi shadcn; then
  echo "already added"
else
  claude mcp add shadcn -- npx shadcn@latest mcp || warn "could not add the shadcn MCP server; Claude Code will still offer the one in .mcp.json"
fi

say "3/4  shadcn skill (teaches Claude your project's shadcn setup)"
npx --yes skills add shadcn/ui || warn "could not install the skill; you can retry later:  npx skills add shadcn/ui"

say "4/4  Python and frontend dependencies (needed for tests and builds)"
[ -d frontend/node_modules ] || (cd frontend && npm install) || warn "npm install failed"
if command -v python >/dev/null 2>&1 || command -v python3 >/dev/null 2>&1; then
  PY=$(command -v python || command -v python3)
  $PY -m pip install -r backend/requirements.txt >/dev/null 2>&1 && echo "ok  backend requirements" || warn "pip install failed; run:  $PY -m pip install -r backend/requirements.txt"
else
  warn "Python 3.12+ not found"
fi

say "Done. Start Claude Code with:  claude"
echo "First prompt to paste: see docs/CLAUDE_CODE_START.md"
