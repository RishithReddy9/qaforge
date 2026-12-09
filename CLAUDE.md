# QAForge — notes for Claude Code

Agentic QA platform. Design: `docs/QAForge_Solution_Design.pdf`. Architecture: `docs/ARCHITECTURE.md`.

## Stack
Python 3.12+ / FastAPI / SQLAlchemy (SQLite) / LangGraph (SQLite checkpointer) / MCP Python SDK v2
(`from mcp.server.mcpserver import MCPServer`) / OpenAI-compatible client for TCS GenAI Lab, Groq, Gemini /
numpy + FTS5 for RAG / Next.js 16 + Tailwind 4 frontend. No Docker, no GitHub.

## Commands
- `python scripts/dev.py dev` — run API :8000, sample app :8100, web :3000
- `python scripts/dev.py test` — backend tests (mock LLM, offline)
- `python scripts/dev.py evals` / `check` — eval scorecard / quality gate
- `python scripts/dev.py reset` — wipe and re-seed data
- `python scripts/dev.py models` — smoke-test configured models

## Rules
1. Agents ask for a **tier**; models only in `backend/app/llm/models.yaml`.
2. Every write to an external system goes through `mcp_gateway.call(..., approval_id=...)`; add new write
   tools to `approval_required` in `backend/app/mcp_client/servers.yaml`.
3. Wrap ticket/doc/code/log text with `wrap_untrusted()` before giving it to a model.
4. New agent = spec YAML + prompt MD + schema in `agents/schemas.py` + mock generator in `llm/mock.py`
   (keeps offline mode and tests working).
5. Gates: use `engine.gate()` in a node that does no other work (nodes re-run on resume).
6. Keep tests offline (`QAFORGE_LLM_MODE=mock`); add a golden case in `evals/` for new agent behaviour.
7. Never forward the analyst's raw questions to the PO: they go through `agents/clarification.py` (context file,
   decisions, knowledge base, cap). Anything not asked must become an assumption with a `source`.
