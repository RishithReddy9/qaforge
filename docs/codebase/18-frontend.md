# 18. The frontend (Next.js 16, React 19, Tailwind 4, shadcn/ui)

Folder: `frontend/` — `app/` (App Router pages, app components, `lib/`), `components/ui/` (shadcn primitives), `lib/utils.ts`,
`components.json`, `next.config.mjs`, `Dockerfile`, `AGENTS.md`. Built with `npm run build` (which type-checks).

## 18.1 Stack and conventions

* **Next.js 16 App Router, React 19, TypeScript 5.9**, every page a client component (`"use client"`) that talks to the API
  with `fetch` — there are no server actions or API routes in the frontend. `frontend/AGENTS.md` (written by `next dev`) warns
  that this Next.js version differs from older training data.
* **Tailwind 4** (`@tailwindcss/postcss`) + **shadcn/ui** (style `base-nova`, primitives on `@base-ui/react`) in
  `components/ui/`: alert, badge, button, card, checkbox, command, dialog, dropdown-menu, empty, input-group, input, label,
  native-select, progress, separator, skeleton, sonner, table, tabs, textarea, tooltip. The shadcn MCP server in `.mcp.json`
  is for developers adding primitives.
* App-specific blocks with no shadcn equivalent live in `app/components/qf.tsx`: `PageHeader`, `Verdict`, `Stat`, `Meter`,
  `Sparkline`, `Status`, `Empty`, `ErrorNote`, `SkeletonRows`, `Json`.
* **Motion** (`motion` package) for the one orchestrated page reveal; CSS keyframes (`qf-pop`, `qf-fade`, `qf-pulse`,
  `qf-shimmer`) for small non-React effects; all disabled under `prefers-reduced-motion`.
* **Fonts** via `next/font/google` (`app/layout.tsx`): Bricolage Grotesque (body), Fraunces (display, optical size axis),
  JetBrains Mono (mono) — variable fonts, so weight extremes (200 vs 800/900) cost nothing. The Docker build needs internet
  for them.
* Plain words on screen (CLAUDE.md): testers do not see run ids, tiers, tokens or agent names; `workflowLabel` renames
  `failure_triage` to "failure sorting".

## 18.2 Talking to the API (`app/lib/`)

| File | Role |
|---|---|
| `api.ts` | `get()` / `send()` with `credentials: "include"` (session cookie), the **`X-QAForge-CSRF: 1`** header on every call, the remembered workspace in **`X-QAForge-Workspace`**, error parsing (`ApiError` with server `code`), a `qaforge:unauthorized` event on 401, and auto-reset of a workspace the server refuses (`workspace_forbidden`). `NEXT_PUBLIC_API_URL` empty = same origin (behind Caddy). |
| `auth.tsx` | `AuthProvider`: loads `/api/auth/status` and `/api/auth/me`; exposes `me`, `can(gate)`, `logout`; `useMay(permission)` decides whether to *offer* a role-limited control ("the API decides"). |
| `nav.ts` | the sidebar menu (`NAV_GROUPS`) and `navVisible` rules: admin-only items, `demoToo` (shown when sign-in is off), `leadToo`. |
| `theme.tsx` | light/dark/system theme in `localStorage` (`qaforge.theme`); `THEME_BOOT` runs inline in `<head>` so a dark-mode user never sees a white flash. |
| `usePoll.ts`, `useLoad.ts` | polling and one-shot loading hooks. |
| `approvals.ts`, `runs.ts` | contexts for pending approvals (poll 15 s) and active runs (poll 4 s); `terminateRun`, `terminateAllRuns`, `workflowLabel`. |
| `toast.tsx` | `useToast()` on top of shadcn Sonner. |
| `testTypes.ts` | functional vs non-functional by technique (mirrors `agents/nfr_checks.py`). |

## 18.3 The shell (`app/layout.tsx`, `components/AppShell.tsx`)

```mermaid
flowchart TD
  L[RootLayout: fonts, THEME_BOOT] --> TP[ThemeProvider] --> AP[AuthProvider] --> TT[TooltipProvider] --> AS[AppShell]
  AS -->|needs_setup| SETUP[/setup/]
  AS -->|not signed in / MFA pending| LOGIN[/login?next=/]
  AS -->|must_change_password| ACC[/account?force=1/]
  AS --> TOUR[TourProvider] --> FR[Frame]
  FR --> SB[Sidebar + pending badge]
  FR --> HD[Header: Ctrl+K search, active runs, WorkspaceSwitcher, UserMenu]
  FR --> PR[PageReveal key=path] --> PG[page or 'choose a workspace' / FirstProjectSetup]
  FR --> CP[CommandPalette]
```

* **Routing guard** (`AppShell`, lines 244-267): first-admin set-up, sign-in (with `?next=`), MFA, forced password change.
  `/login` and `/setup` are public.
* **Workspace gate** (`Frame`): loads `/api/workspaces`; pages render only with an active workspace, except `/account`,
  `/connections`, `/users`. With no workspaces an admin sees `FirstProjectSetup`; others are told to ask an admin.
* **Header**: the search button (Ctrl+K), an **active-runs indicator** (one run → link with its step; several → menu with
  terminate one/all), the workspace switcher and the user menu (account, tour, theme, sign out). When a polled run disappears it
  toasts the outcome with an "Open run" action.
* **Sidebar** (`Sidebar.tsx`): grouped menu, collapsible groups remembered in `localStorage`, an ember bar on the active item,
  a badge with the number of pending approvals on *My work*, a mobile drawer.

### Menu (`lib/nav.ts`)

| Group | Item | Route | Visible to |
|---|---|---|---|
| Work | My work | `/` | everyone |
| | Stories | `/stories` | everyone |
| | Test cases | `/tests` | everyone |
| | Triage Board | `/triage` | everyone |
| | Impact Analyzer (test evidence) | `/release-gate` | everyone |
| | Ask | `/ask` | everyone |
| | Reports | `/reports` | everyone |
| Admin | AI oversight | `/oversight` | admins, leads (and everyone when sign-in is off) |
| | Setup | `/connections` | admins, leads (leads may only describe applications) |
| | Users | `/users` | admins |

(CLAUDE.md lists the tester menu as "My work, Stories, Test cases, Failures, Test evidence, Ask, Reports"; in the current code
the Failures and Test evidence entries are labelled **Triage Board** and **Impact Analyzer**.)

## 18.4 Pages

| Route | File | What it does | Main API calls |
|---|---|---|---|
| `/` My work | `app/page.tsx` | items waiting for you (approvals you may decide, cycle tests to run, evidence warnings, next steps for assigned stories), in-app notices, problems | `/api/work/mine`, `/api/work/notices/{id}/read` |
| `/stories` | `stories/page.tsx` | story list | `/api/stories` |
| `/stories/[key]` | `stories/[key]/page.tsx`, `Assumptions.tsx`, `StoryPath.tsx` | story workspace: ACs with testability, ambiguity, the story path and next step, assignee and due date, PO replies to confirm, "code for this story" picker, generate tests, automation (suggestions, target, start), assumptions to confirm/correct in one batch, coverage graph, cases of this story | `/api/stories/{key}`, `/generate`, `/api/coverage/{key}`, `/api/tests`, `/api/work/stories/{key}/*` |
| `/review` | `review/page.tsx`, `GatePanel.tsx` | Approvals queue (J/K move, A approve, R reject); each gate type has its own panel: answer questions or correct assumptions, approve/edit/reject cases or ask for more, check a bug draft (editable), choose a triage category, review generated scripts with diffs and validation, approve a PR with editable title/body, approve a Jira comment, quarantine, heal | `/api/approvals?status=all`, `/api/approvals/{id}`, `/decide`, `/request-approval` |
| `/runs/[id]` | `runs/[id]/page.tsx`, `RunStepper.tsx` | one run: steps, gates, results, created cases, scripts, PR, trace tree | `/api/runs/{id}`, `/trace`, `/api/tests` |
| `/tests` | `tests/page.tsx`, `TypeFilterBar.tsx`, `Automation.tsx` | the library grouped by story, functional/non-functional filter, result and automation badges, record manual results | `/api/tests`, `/api/tests/results` |
| `/cycles` | `cycles/page.tsx` | test cycles: create, assign, record results, draft a bug from a failure, sign off | `/api/cycles*` |
| `/triage` | `triage/page.tsx` | Triage Board: recent CI runs, failed tests and their sorting, start sorting, sync CI, workflow inventory, defects, mark fixed (release approvers) | `/api/ci/*`, `/api/defects*` |
| `/release-gate` | `release-gate/page.tsx`, `ImpactCard.tsx` | Impact Analyzer: PR/commit checks with evidence and impact advice; check the latest commit | `/api/gate/*` |
| `/ask` | `ask/page.tsx` | Ask-QA with citations, confidence, degraded-retrieval note, helpful/not helpful | `/api/ask`, `/api/ask/{id}/feedback` |
| `/reports` | `reports/page.tsx`, `ReportDownloads.tsx`, `DetailReport.tsx`, `TestCoverageReport.tsx` | testing reports (coverage, traceability, failures, sign-offs) with HTML/PDF downloads | `/api/reports/*`, `/api/governance/signoffs` |
| `/oversight` | `oversight/page.tsx` | AI oversight hub: Safety, Evals, Governance, Metrics, Observability (admin), Operations; system health | `/api/health/details` |
| `/safety` | `safety/page.tsx`, `admin/AgentControls.tsx` | kill switch & budgets, red-team, guardrail activity; states the limits of injection detection plainly | `/api/safety/*`, `/api/admin/guardrails` |
| `/evals` | `evals/*` | offline evals (scorecard, trend, on-demand DeepEval run) and online evals | `/api/admin/evals*` |
| `/governance` | `governance/page.tsx`, `components/governance/*`, `admin/ReleaseSignoff.tsx`, `admin/SignIns.tsx` | Overview (fit to release, blockers with fixes), Controls, Changes (diff + eval evidence + decision), Audit trail (search, verify, seal, export), Access (sign-ins, sessions), release sign-off | `/api/governance/*`, `/api/auth/admin/*` |
| `/metrics` | `metrics/page.tsx`, `MetricArea.tsx`, `MetricCharts.tsx` | cost (admin), guardrails, evaluation, Azure services | `/api/reports/metrics` |
| `/admin` Operations | `admin/page.tsx`, `admin/sections.tsx`, `SyncPanel.tsx`, `admin/ObservabilityPanel.tsx`, `admin/LangfuseTraces.tsx` | tabs: Agents, Observability, Sync, Models & fallbacks, Runs & traces, Project context, Team memory, Knowledge & tools | `/api/admin/*`, `/api/sync` |
| `/connections` Setup | `connections/*` | step 1 Connect (Jira, GitHub credentials, test), step 2 Workspace (pick project, space, repo, branch, workflow, app URL), step 3 Members, step 4 Describe the application (onboarding), workspace settings, the health checklist | `/api/connections*`, `/api/workspaces*`, `/api/setup/health`, `/api/onboarding/*`, `/api/workspace-settings` |
| `/users` | `users/page.tsx` | accounts: add (temporary password), role, disable, reset password/MFA, unlock, revoke sessions | `/api/auth/users*` |
| `/account` | `account/page.tsx`, `MfaEnroll.tsx` | change password, set up/turn off MFA, recovery codes, own sessions; shows how you signed in (local or Microsoft) | `/api/auth/*` |
| `/login` | `login/page.tsx`, `AuthCard.tsx` | password → TOTP/recovery code or enrolment; **"Sign in with Microsoft"** button when `status.entra` is true (a plain link to `/api/auth/entra/start`); maps `?sso_error=` codes to messages | `/api/auth/login`, `/mfa/verify` |
| `/setup` | `setup/page.tsx` | create the first admin (with set-up token if required), then forced MFA enrolment | `/api/auth/setup` |
| `/onboarding`, `/security` | redirects | kept for old links → `/connections#describe`, `/governance#access` | — |

`/login` and `/account` include the uncommitted Entra ID changes.

## 18.5 Patterns worth knowing

* **Read-only approval panels.** When `can_decide` is false, `GatePanel` wraps the decision UI in `<fieldset disabled>`; CSS
  hides every `.qf-decide` element inside a disabled fieldset (`globals.css:243`), and a "Send approval request to lead" bar
  appears instead (`POST /request-approval`).
* **Responsive tables.** Tables with class `qf-stack` turn into cards on narrow screens, each cell labelled from its
  `data-label` attribute (`globals.css:231-236`).
* **Tabs in the URL hash** (`components/Tabs.tsx`), so a tab survives reload and can be linked to (`/governance#access`).
* **One page-load reveal** (`PageReveal.tsx`): the page's top-level blocks rise in a short stagger with Motion; "nothing else
  on the site animates a page or tab change, so motion always means 'new page'". Skipped for reduced motion.
* **Command palette** (`CommandPalette.tsx`, Ctrl/Cmd+K): pages you may see, actions (tour, approvals, cycles, account, theme,
  sign out), live runs and stories; filtering is "every word must match label or hint", not cmdk's fuzzy matcher.
* **Guided tour** (`Tour.tsx`): custom, step targets are `data-tour` attributes (`sidebar`, `needs-you`, `nav-stories`,
  `nav-gate`, `user-menu`, `gate-form`, `triage-board`, `review-list`, `users-head`…); tours `main`, `gate`, `triage`, `review`;
  seen-state per user in `localStorage`; restartable from the user menu and the palette.
* **Charts** (`MetricCharts.tsx`): two SVG forms only — `DayBars` (change over time) and `BarList` (which is biggest), one
  measure and one colour each, no legend, attributes only (no inline styles).
* **MFA QR** (`MfaEnroll.tsx`): adds a `viewBox` to the server's SVG so it scales whole, and keeps it on a white background in
  dark mode.

## 18.6 Theme (`app/globals.css`)

"One dominant colour (verdigris ink, hue ~205) and one sharp accent (ember, hue ~42). … Every colour lives here as a CSS
variable." (`globals.css:7-11`). Variables are OKLCH: paper/ink surfaces, `--primary` verdigris, `--ember` and `--ember-ink`
(ember as text with ≥4.5 contrast), status colours `--ok`/`--warn`/`--bad` with soft variants, a dark ink sidebar, chart
colours, and atmosphere variables (`--glow-a`, `--glow-b`, `--grid`) for layered background gradients. A `.dark` block
overrides every variable; Tailwind tokens (`bg-primary`, `text-ember`, `border-border`, `bg-sidebar`…) map to them through
shadcn's Tailwind CSS. Coarse pointers get 40 px minimum tap targets.

## 18.7 Build and container

`frontend/Dockerfile`: `node:22-alpine` build stage (`npm ci`, `npm run build` with `NEXT_PUBLIC_API_URL=""` so the browser only
talks to one origin), then a runtime stage that upgrades Alpine packages and **removes npm, corepack and yarn** ("not needed to
run the app, and their bundled packages fail the release scan"). See [19-deployment-scripts-ci.md](19-deployment-scripts-ci.md).
