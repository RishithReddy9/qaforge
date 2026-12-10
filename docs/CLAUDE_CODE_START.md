# Starting with Claude Code

1. Unzip, open a terminal in the project folder.
2. Run the setup script once:
   - macOS / Linux / Git Bash: `bash scripts/setup_claude_code.sh`
   - Windows PowerShell: `powershell -ExecutionPolicy Bypass -File scripts\setup_claude_code.ps1`
   It adds the shadcn MCP server and the shadcn skill (it does not touch your code or keys).
3. Start Claude Code in the project folder: `claude`
4. Paste this first prompt:

```
Read CLAUDE.md and docs/ROADMAP.md first. Then do roadmap item 1 (UI redesign) only:
initialise shadcn in frontend/, apply the frontend aesthetics rules in CLAUDE.md, and rework the app shell,
Dashboard and the six Trust pages (Release gate, Safety, Security, Evals, Governance, Reports) first.
Keep all behaviour, approvals, the tour, Ctrl+K palette and dark mode working.
Run `npm run build` and `python scripts/dev.py test` before you finish, and show me screenshots at 1360px and 390px.
Stop after that and wait for my review.
```

5. Next prompts, one at a time: roadmap item 2 (pipeline), then 3 (Azure guardrails), then 4–5.
6. Put your model keys only in `.env` on your machine/server (copy `.env.example`). Never paste keys into the chat.
