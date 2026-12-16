# 15. Reports, metrics and observability

Files: `backend/app/core/observability.py` (logging, run context, spans, OpenTelemetry export, audit and guardrail events),
`backend/app/reporting/` (`metrics.py`, `detail.py`, `reports.py`, `report_pdfs.py`, `pdf.py`, `evidence_pack.py`,
`coverage_report.py`, `eval_meta.py`, `langfuse.py`), routes in `backend/app/api/report_routes.py` and `api/routes.py`
(`/api/admin/observability*`, `/api/admin/llm`, `/api/admin/guardrails`). Frontend: `frontend/app/reports/page.tsx`,
`frontend/app/metrics/page.tsx`, `MetricArea.tsx`, `MetricCharts.tsx`, `DetailReport.tsx`, `ReportDownloads.tsx`,
`TestCoverageReport.tsx`, `admin/ObservabilityPanel.tsx`, `admin/LangfuseTraces.tsx`.

> `core/observability.py` and the Langfuse pieces have uncommitted changes in the working tree; this section describes the
> current files.

## 15.1 Three record streams

| Stream | Table | Written by | Contains |
|---|---|---|---|
| **Spans** | `spans` | `span()` context manager | tree of workflow → agent → llm / tool / retrieval / guardrail / gate, with duration, status, attributes |
| **Audit events** | `audit_events` | `audit()` | who did what to what (hash-chained, never purged by default) |
| **Guardrail events** | `guardrail_events` | `guardrail_event()` | every safety decision: layer (input/retrieval/action/output), rule, outcome (passed/flagged/redacted/blocked/fallback/unavailable), counts, never text |

Plus model calls (`llm_calls`), agent runs (`agent_runs`) and workflow runs (`workflow_runs`). All writes are wrapped so
**"tracing must never break the product"** (`observability.py:329-330`).

### Logging

`setup_logging()` emits one JSON object per line to stdout and to a rotating file `data/logs/qaforge.log` (5 × 5 MB), adding
`run_id` when inside a run. Chatty libraries are turned down — notably `nemoguardrails`, which "at INFO … logs every prompt it
screens", and Presidio's per-entity warnings.

## 15.2 Spans and export (App Insights, Langfuse)

```python
# backend/app/core/observability.py:265-266
_OTEL_FIELDS = frozenset({"agent", "tier", "provider", "model", "sensitive", "fallback", "tokens_in", "tokens_out", "cost_usd",
                          "cache_hit", "write", "ok", "n", "k", "incremental", "resumed"})
```

`span(name, kind, **attributes)` (lines 269-330) records a span in SQLite with its parent (contextvar), adds the active
**workspace**, and — when an exporter is configured — mirrors it as an OpenTelemetry span. **Only the allow-listed metadata
fields above are exported**, plus `qaforge.run_id`: never prompts, answers or ticket text (CLAUDE.md: traces get "metadata only").

* **Azure Application Insights** when `APPLICATIONINSIGHTS_CONNECTION_STRING` is set (`AzureMonitorTraceExporter`). The
  exporter's own usage reporting to Microsoft is disabled (`APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL`). Behind a TLS-inspecting
  proxy it verifies against the **OS certificate store** via a `requests` session with a `truststore` SSL context — verification
  stays on (CLAUDE.md rule 11).
* **Langfuse** when `LANGFUSE_BASE_URL` (HTTPS), `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` are set: OTLP/HTTP to
  `<base>/api/public/otel/v1/traces` with Basic auth. Spans are tagged `qaforge-workspace:<KEY>`; LLM spans are typed
  `generation`/`embedding` with the model name; errors are marked `ERROR`.
* `export_state` distinguishes *configured* from *exporting* (an exporter that fails to start reports the error type only,
  because "exporter errors can include credentials").
* `test_appinsights()` sends one empty connection-test span and reports whether Azure accepted it
  (`POST /api/admin/observability/test`, audited).
* `reporting/langfuse.traces(project, days, cursor)` reads back the workspace's root observations through Langfuse's v2
  Observations API (tag filter), joins local activity, and pages with a cursor; errors become plain messages (401 keys, 403
  access, 404 API, 429 rate limit). Shown in Operations → Observability (`GET /api/admin/observability/langfuse`).

Generic OTLP export to arbitrary endpoints was removed on purpose.

## 15.3 Metrics page (`reporting/metrics.py`)

"Every area has the same shape, so one view draws all of them":
`{id, label, scope, note, stats: [{label, value, tone, hint}], charts: [{title, kind: days|bars, unit, data, empty}], tables}`.

```python
# backend/app/reporting/metrics.py:408-413
def build(project: str, days: int, admin: bool) -> dict:
    """The Metrics page. `admin` adds cost and the Azure setup view. Observability is on the Operations page and
    governance and security have their own page."""
    areas = ([cost(days)] if admin else []) + [guardrails(days), evaluation(days)]
    return {"generated_at": utcnow().isoformat() + "Z", "days": days, "workspace": project, "areas": areas,
            "azure": azure(days) if admin else None}
```

* **Cost** (admins): spend per day, by model/agent/workflow, tokens, cache hits, fallbacks, and **unpriced calls labelled as
  unpriced** — cost is token counts × list prices from `models.yaml` (`llm/pricing.py`), never estimated silently.
* **Guardrails**: decisions per rule and outcome, blocked inputs, redactions.
* **Evaluation**: eval scorecard, online DeepEval scores, Ask ratings.
* **Azure** (admins): the state of each Azure service (OpenAI/Foundry, AI Search, Content Safety, Language, App Insights).
* **Observe** (`observe`, used on Operations → Observability): model and tool health — calls, error rates, latency percentiles,
  fallbacks — for the current or all workspaces.

`GET /api/reports/metrics?days=` serves it; `GET /api/admin/llm` summarises model calls by provider/model.

## 15.4 Reports (`reporting/`, `report_routes.py`)

Every HTML report is a **single self-contained file** (inline CSS, no network) "so it can be emailed or archived"; PDFs use one
ReportLab layout (`pdf.render`, every value escaped).

| Report | Builder | Endpoints (`/api/reports/…`) |
|---|---|---|
| Detailed reports: traceability, failure triage, eval trend, safety, access & security, cost, governance, observability | `detail.build(name, …)` — all share `{title, generated_at, note, stats, sections, options?, trends?}` | `detail/{name}`, `detail/{name}.html`, `detail/{name}.pdf` |
| Test coverage (by cases, functional vs non-functional; **not** code coverage) | `coverage_report` | `test-coverage`, `.html`, `.pdf` |
| Sign-off checks | `reports.readiness_report` / `report_pdfs.readiness` | `readiness`, `.html`, `.pdf` |
| AI system card (agents, models, guardrails, evals, limits) | `reports.system_card_data` | `system-card`, `.html`, `.pdf` |
| Run report | `reports.run_report_data` | `run/{id}`, `.html`, `.pdf` |
| Audit export | `report_pdfs.audit` | `audit.pdf` |
| Release evidence pack (readiness, evals, red-team, approvals, audit) | `evidence_pack.collect` — what a sign-off freezes | `evidence.html`, `evidence.pdf` |
| Online evals | | `online-evals.pdf` |

"Everything is read from what QAForge recorded. Where it has no data it says so; it never fills a gap with a guess"
(`detail.py` docstring). The Reports page (`frontend/app/reports/page.tsx`) merges what used to be the Developer tools page.
`eval_meta.current()` records the golden-set version (hash) and the models an eval ran with, so the trend report can tell runs
apart.
