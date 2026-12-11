# QAForge — notes for Claude Code

QAForge is an agentic QA platform: Jira stories → clarifying questions → test cases (critic loop) → human review →
the test library (QAForge's own) + automation + pull request → test results → CI failure triage → test evidence. **A person approves every step that writes to
an outside system.** It is a personal hackathon project (sample/demo data only, no company data) deployed on Azure.

**Priorities, in this order:** Safety · Security · Evals · Governance · Reporting. Features that do not serve these or the
core flow above are not wanted. When in doubt, cut, don't add.

Design: `docs/QAForge_Solution_Design.pdf` · Architecture: `docs/ARCHITECTURE.md` · Roadmap for you: `docs/ROADMAP.md` ·
For users: `docs/TESTER_GUIDE.md` · Setting up and running: `docs/ADMIN_SETUP.md`. Update these when behaviour changes.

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
the fake uses it. Never add a code path in `app/` that returns canned model output.

There is no demo mode for tools either: the product talks only to real Jira/Confluence Cloud and GitHub, and says "not
connected" when it cannot. The Jira and CI stand-ins live in `backend/tests/doubles/` and are for tests and evals only.
`sample-app/` and `scripts/seed_real.py` are optional demo material that the product never reads by default.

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
    gateway sends the mapping with every call. There is no default workspace and nothing falls back to `.env`: a new
    installation has no workspace until an admin creates one.
16. Background work for a workspace runs inside `context.use(key)` or a `RunContext(project=key)`.
18. Coverage is measured by CI, never computed here. Label anything estimated.
20. QAForge is the system of record for test cases and results (`app/testing/library.py`). TestRail was removed on purpose:
    do not add it back. A case enters the library only through an approved review gate.
19. QAForge clones each workspace's repository itself (`app/workspaces/repo.py`, `data/repos/`). Never write to or reset a
    folder a person chose (`source_path`).

## Product surface (sidebar)
Everyone: My work (home), Stories, Test cases (with Test cycles), Failures, Test evidence, Ask, Reports (coverage,
traceability, failures, sign-off). Admins also: AI oversight (Governance & security, Safety, Evals, Metrics,
Operations, oversight reports), Setup (connect, workspace, members, describe the app, day-to-day settings), Users.
Header: workspace switcher. Screens use plain words; run ids, model tiers, tokens and agent names are shown to admins only.
Day-to-day settings live on the web (`app/services/app_settings.py`); `.env` keeps what starts the server and secrets.
Removed on purpose: Test drive, AI app testing, mock mode, manual re-ingest, code scanning / security findings / AI code
review, a separate Security page, Langfuse and generic OTLP export (traces go to Azure Application Insights only), Jenkins,
Slack, QAForge's own MCP server for IDEs, access tokens, inbound webhooks, the CI release-gate client, agent autonomy
levels (the approval lists are the control), demo mode, the test database and Figma/API-spec tools, the default workspace.
In-app notices are wanted (`app/services/notices.py`; no email or chat). They show on My work, with a count in the menu.
Automation is never part of test generation: a person picks the cases after they are published (`workflows/automation.py`).
A case is "automated" only once its test is merged and has passed in CI. Generated code runs only in the isolated runner
(`testing/script_runner.py`), never on the server. A story's new code comes from the pull request the tester picked
(`services/story_code.py`): read it, never check it out or run it.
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
