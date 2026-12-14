# QAForge — notes for Claude Code

QAForge is an agentic QA platform: Jira stories → clarifying questions → test cases (critic loop) → human review →
the test library (QAForge's own) + automation + pull request → test results → CI failure triage → test evidence. It is web-only: testers and leads do everything in the web page, against real
Jira/Confluence Cloud, GitHub and GitHub Actions. Nothing in the product is specific to the demo app. **A person approves every step that writes to
an outside system** (the only exception is rerunning a CI job). It is a personal hackathon project (sample/demo data only, no company data) deployed on Azure.

**Priorities, in this order:** Safety · Security · Evals · Governance · Reporting. Features that do not serve these or the
core flow above are not wanted. When in doubt, cut, don't add.

Design: `docs/QAForge_Solution_Design.pdf` · Architecture: `docs/ARCHITECTURE.md` · Tester guide: `docs/TESTER_GUIDE.md` ·
Admin setup: `docs/ADMIN_SETUP.md` · Roadmap for you: `docs/ROADMAP.md`.

## Stack
Python 3.12+ / FastAPI / SQLAlchemy (SQLite) / LangGraph (SQLite checkpointer) / MCP Python SDK v2
(`from mcp.server.mcpserver import MCPServer`) / OpenAI-compatible client for TCS GenAI Lab, Azure AI Foundry, Groq, Gemini /
numpy + FTS5 for RAG / Next.js 16 + React 19 + Tailwind 4 frontend. Deployed on one Azure VM with Docker Compose
(`deploy/`, `docs/AZURE_DEPLOYMENT.md`).

## Commands
- `python scripts/dev.py dev` — API :8000, sample app :8100, web :3000
- `python scripts/dev.py test` — backend tests (offline; use a **test-only** fake model)
- `python scripts/dev.py evals` / `check` — eval scorecard / quality gate (**needs real model keys**)
- `python scripts/dev.py reset` — wipe and re-seed data · `python scripts/dev.py models` — smoke-test configured models
- `python scripts/dev.py ingest` — developer shortcut only; the app syncs by itself (`SYNC_INTERVAL_MINUTES`)
- Frontend: `cd frontend && npm run build` must pass (it type-checks).

## There is NO mock LLM mode — do not add one
The application always calls real models. The old `QAFORGE_LLM_MODE`, `llm/mock.py` and `settings.is_mock_llm` are gone.
Tests install a fake provider from `backend/tests/support/fake_llm.py` (`fake_llm.install()` in `conftest.py`); it lives
in `tests/` only. Agents pass the structured data behind a prompt as `inputs=` to `gateway.complete()`; real providers ignore it,
the fake uses it. Never add a code path in `app/` that returns canned model output. The Jira/CI simulators are no longer part of
the product: they are test doubles under `backend/tests/doubles/`. There is no demo mode.

## Rules
1. Agents ask for a **tier**; models only in `backend/app/llm/models.yaml`.
2. Every write to an external system goes through `mcp_gateway.call(..., approval_id=...)`; add new write tools to
   `approval_required` in `backend/app/mcp_client/servers.yaml` and to `must_require_approval` in `governance/policy.yaml`.
3. Wrap ticket/doc/code/log text with `wrap_untrusted()` before it reaches a model. PII/secrets are redacted in the gateway.
4. New agent = spec YAML + prompt MD + schema in `agents/schemas.py` (+ a generator in `tests/support/fake_llm.py` for tests).
5. Gates: use `engine.gate()` in a node that does no other work (nodes re-run on resume).
6. Add a golden case in `evals/` for any new agent behaviour. Evals run on real models and gate releases.
7. Never forward the analyst's raw questions to the PO: they go through `agents/clarification.py`.
8. Code gates (`heal`, `automation`, `publish_pr`) need a lead/admin and a second person (`governance/policy.yaml`).
   A tester sees "Send approval request to lead" instead of the decision buttons (`can_decide()` in `governance/roles.py`).
9. Database: **only add new tables** (`create_all` does not alter existing ones). Never rename/alter columns.
10. Secrets: never commit `.env`, never print keys, never ask for keys in chat. Name the `.env` key to set instead.
11. TLS: never recommend disabling verification. Behind an inspecting proxy the trace exporter uses the OS certificate store.
12. Auth/MFA/roles: `docs/ADMIN_SETUP.md`. Sessions are httpOnly cookies + `X-QAForge-CSRF: 1`. `QAFORGE_AUTH=off` means roles are not enforced.
13. Python on the office laptop uses the OLD `scripts/dev.py`: never make the app depend on changes to it. Docs use `pip`/`python`.

## Workspaces
14. A workspace key is a Jira project key and is what every `project` column holds. Never trust a project sent by the browser:
    in a request use `workspaces.context.current()`, and call `context.check(obj.project)` before returning or changing any
    object found by id. New endpoints that touch project data need a membership test in `tests/test_workspaces.py`.
15. MCP servers must not read project/repo settings from env at import. Use `ws_value()` in `mcp-servers/_common.py`; the
    gateway sends the mapping with every call. Only the default workspace may fall back to `.env`.
16. Background work for a workspace runs inside `context.use(key)` or a `RunContext(project=key)`.
18. Coverage is measured by CI, never computed here. Label anything estimated.
20. QAForge is the system of record for test cases and results (`app/testing/library.py`). TestRail was removed on purpose:
    do not add it back. A case enters the library only through an approved review gate.
19. QAForge clones each workspace's repository itself (`app/workspaces/repo.py`, `data/repos/`). Never write to or reset a
    folder a person chose (`source_path`).

## Product surface (sidebar)
Tester menu: My work (home), Stories, Test cases (grouped by story), Failures, Test evidence, Ask, Reports.
Admin: **AI oversight** (Safety, Evals, Governance & security, Metrics, Operations incl. Observability and Sync), Setup, Users.
Screens use plain words ("approval", "failure sorting"); testers do not see run ids, model tiers, tokens or agent names.
In-app notices in "My work" are wanted. No email or chat notifications.
Test evidence warns and never blocks. Do not call anything else "release readiness".
Removed on purpose: Jenkins, Slack, demo mode, QAForge's own MCP server for IDEs, `QAFORGE_API_TOKEN`, webhooks, the CI
release-gate client, the autonomy setting, Developer tools page (merged into Reports), Test drive, AI app testing, mock mode,
manual re-ingest, code scanning / security findings / AI code review, generic OTLP export.
Traces go to Azure Application Insights and, when `LANGFUSE_*` is set, to Langfuse (`core/observability.py`). Both get
metadata only (`_OTEL_FIELDS`: agent, tier, model, tokens, cost, status), never prompts, answers or ticket text.
Automation is never part of test generation: a person starts it for a story after its cases are published (`workflows/automation.py`).
AI-specific checks run automatically for stories about AI features (`agents/ai_checks.py`).
Metrics page = `app/reporting/metrics.py` (one shape per area, one view). Cost = token counts × list prices in `models.yaml`
(`app/llm/pricing.py`); a new model needs a price there. A model without one is shown as unpriced, never as free.

---

# Frontend aesthetics

Avoid generic AI aesthetics. Make creative, distinctive choices.

## Typography
- Never use Inter, Roboto, Open Sans, Lato, Arial, or system fonts.
- Body: Bricolage Grotesque. Display: Fraunces. Mono: JetBrains Mono.
- Use weight extremes: 200 vs 800, not 400 vs 600.
- Size jumps of 3x+, not 1.5x.

## Color & theme
- Commit to a single dominant color with one sharp accent.
- All colors live in CSS variables in `app/globals.css`.
- Forbidden: purple-to-blue gradients on white backgrounds.

## Backgrounds
- Layered CSS gradients or geometric patterns over solid colors.
- Hero sections must have atmospheric depth.

## Motion
- CSS-only for non-React. Motion (formerly Framer Motion) for React.
- One well-orchestrated page-load reveal beats scattered micro-interactions.

## Components
- Always use shadcn/ui primitives where they exist (Button, Card, Dialog, Form).
- Never hand-roll a component that exists in the shadcn registry.
- Tailwind classes only. No inline styles. No CSS modules.

## Notes for applying this to the current frontend
- The UI is "not fluid" yet: pages are cards and tables with little hierarchy. Redesign around the five trust areas, keep the flows.
- shadcn primitives live in `frontend/components/ui/`; app-specific blocks (Stat, Meter, Verdict, PageHeader) in
  `frontend/app/components/qf.tsx`.
- Colours are CSS variables used as Tailwind tokens (`bg-navy`, `text-teal`, `border-line` …) with `.dark` overrides in `globals.css`.
  Re-theme through the variables, keep dark mode working, and keep the QR code on a white background (MFA screen).
- Keep: custom guided tour (`data-tour` attributes), Ctrl+K command palette, toasts, responsive tables (`data-label` stacking),
  `<fieldset disabled>` + `.qf-decide` pattern for read-only approval panels, `prefers-reduced-motion` support.
- Page and tab changes already reveal with `.qf-enter`; replace with one orchestrated reveal (Motion) rather than adding more.
- `next/font/google` for Bricolage Grotesque, Fraunces and JetBrains Mono (build needs internet; the Docker build on Azure has it).
- Verify with `npm run build`, then screenshot every page at 1360px and 390px, light and dark.
