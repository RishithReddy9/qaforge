"""Metrics: cost, guardrails, evaluation and the state of each Azure service (plus observability for the Operations page).

Every area has the same shape, so one view draws all of them:
    {id, label, scope, note, stats: [{label, value, tone, hint}], charts: [{title, kind: days|bars, unit, data, empty}],
     tables: [pdf.section(...)]}
Everything is counted from what QAForge recorded. Where there is no data it says so; nothing is estimated except where labelled."""
from __future__ import annotations

import os
from collections import Counter, defaultdict
from datetime import timedelta
from statistics import median
from typing import Iterable

from sqlalchemy import func, or_, select

from app.core import observability
from app.db.base import utcnow
from app.db.models import Approval, AskEvaluation, EvalResult, GuardrailEvent, LLMCall, Span, SyncRun, WorkflowRun
from app.db.session import session_scope
from app.governance import registry
from app.llm import pricing
from app.llm.providers import get_provider
from app.reporting import pdf
from app.reporting.detail import _drill, _group, _stat
from app.safety import azure_guardrails

AZURE_RULES = {"prompt_shields": "Prompt Shields", "text_moderation": "Text moderation", "groundedness": "Groundedness",
               "protected_material": "Protected material", "pii_detection": "PII detection"}


def _area(id_: str, label: str, stats: list, charts: list = (), tables: list = (), note: str = "", scope: str = "All workspaces") -> dict:
    return {"id": id_, "label": label, "scope": scope, "note": note, "stats": stats, "charts": list(charts), "tables": list(tables)}


def _chart(title: str, kind: str, unit: str, data: list[dict], empty: str) -> dict:
    return {"title": title, "kind": kind, "unit": unit, "data": data, "empty": empty}


def _per_day(items: Iterable, when, value, days: int) -> list[dict]:
    today = utcnow().date()
    totals: dict = defaultdict(float)
    for x in items:
        totals[when(x).date()] += value(x)
    span = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]
    return [{"label": d.isoformat(), "value": round(totals.get(d, 0), 10)} for d in span]


def _bars(totals: dict[str, float], top: int = 10) -> list[dict]:
    rows = sorted(totals.items(), key=lambda kv: -kv[1])
    if len(rows) > top:
        rows = rows[: top - 1] + [("Everything else", sum(v for _, v in rows[top - 1:]))]
    return [{"label": k, "value": round(v, 10)} for k, v in rows if v]


def _sum_by(items: Iterable, key, value) -> dict[str, float]:
    out: dict[str, float] = defaultdict(float)
    for x in items:
        out[key(x) or "-"] += value(x)
    return out


def money(v: float) -> str:
    """Small amounts keep enough decimals to not read as $0."""
    if v == 0:
        return "$0.00"
    if 0 < v < 0.000001:
        return "<$0.000001"
    if 0 < v < 0.0001:
        return f"${v:.6f}"
    return f"${v:,.2f}" if v >= 1 else f"${v:.4f}"


def _pct(part: float, whole: float) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "-"


def _percentile(values: list[int], q: float) -> int:
    if not values:
        return 0
    v = sorted(values)
    return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]


def _secs(ms: float) -> str:
    return f"{ms / 1000:.1f}s" if ms >= 1000 else f"{int(ms)}ms"


def _model(ref: str) -> str:
    return ref.replace("genailab-maas-", "")


def _calls(days: int) -> list[LLMCall]:
    with session_scope() as s:
        return list(s.scalars(select(LLMCall).where(LLMCall.created_at >= utcnow() - timedelta(days=days))))


# ------------------------------------------------------------------------------------------------ cost
def cost(days: int) -> dict:
    calls = _calls(days)
    def model(c: LLMCall) -> str:
        return pricing.model_ref(c.provider, c.model)

    metered = [c for c in calls if not c.cache_hit and (c.tokens_in or c.tokens_out or c.cost_usd)]
    metered_ids = {c.id for c in metered}
    estimates = {c.id: pricing.estimate(model(c), c.tokens_in, c.tokens_out, c.tier) for c in metered}
    charges = {c.id: c.cost_usd or (estimates[c.id] or 0.0) for c in metered}
    unpriced = {c.id for c in metered if not c.cost_usd and estimates[c.id] is None}

    def charge(c: LLMCall) -> float:
        return charges.get(c.id, 0.0)

    def amount(rows: list[LLMCall]) -> str:
        total = sum(charge(c) for c in rows)
        missing = any(c.id in unpriced for c in rows)
        if missing:
            return f"{money(total)} + unpriced" if total else "Unpriced"
        return money(total)

    def group(key) -> dict[str, list[LLMCall]]:
        groups: dict[str, list[LLMCall]] = defaultdict(list)
        for c in calls:
            groups[key(c) or "-"].append(c)
        return dict(sorted(groups.items(), key=lambda entry: (-sum(charge(c) for c in entry[1]), str(entry[0]))))

    def table(title: str, head: str, key) -> dict:
        rows = [[name, len(rs), f"{sum(r.tokens_in for r in rs):,}", f"{sum(r.tokens_out for r in rs):,}", amount(rs)]
                for name, rs in group(key).items()]
        return pdf.section(title, [head, "Calls", "Tokens in", "Tokens out", "Estimated cost"], rows,
                           [5, 1, 2, 2, 3], empty="No model calls in this period.")

    def rate_label(rate: float | None) -> str:
        return "Unpriced" if rate is None else f"${rate:g}"

    model_rows = []
    for (ref, embedding), rows in group(lambda c: (model(c), c.tier == "embedding")).items():
        if not ref or ref == "-":
            continue
        p_in, p_out = pricing.rates_of(ref, "embedding" if embedding else "")
        model_rows.append([
            ref, "Embedding" if embedding else "Chat", sum(c.id in metered_ids for c in rows),
            f"{sum(c.tokens_in for c in rows):,}", f"{sum(c.tokens_out for c in rows):,}",
            rate_label(p_in), "—" if embedding else rate_label(p_out), amount(rows),
        ])

    today = [c for c in metered if c.created_at.date() == utcnow().date()]
    runs = {c.run_id for c in metered if c.run_id}
    run_calls = [c for c in metered if c.run_id]
    run_cost = sum(charge(c) for c in run_calls)
    average = "-"
    if runs:
        average = money(run_cost / len(runs))
        if any(c.id in unpriced for c in run_calls):
            average = f"{average} + unpriced" if run_cost else "Unpriced"
    cached = sum(c.cache_hit for c in calls)
    t_in, t_out = sum(c.tokens_in for c in metered), sum(c.tokens_out for c in metered)
    return _area(
        "cost", "Cost",
        [_stat("Estimated spend", amount(metered), "navy", f"last {days} days"),
         _stat("Today", amount(today), "navy", "since midnight UTC"),
         _stat("Per workflow run", average, "navy", f"average of {len(runs)} run(s)"),
         _stat("Tokens", f"{t_in + t_out:,}", "navy", f"{t_in:,} in ? {t_out:,} out"),
         _stat("Answered from cache", cached, "teal", f"{_pct(cached, len(calls))} of {len(calls)} call records"),
         _stat("Calls with no price", len(unpriced), "amber" if unpriced else "teal",
               "Set a rate for these models" if unpriced else "No unpriced usage")],
        [_chart("Spend per day", "days", "usd", _per_day(metered, lambda c: c.created_at, charge, days), "No priced spend in this period."),
         _chart("Spend by agent", "bars", "usd", _bars(_sum_by(metered, lambda c: c.agent or ("Embeddings" if c.tier == "embedding" else "-"), charge)), "No priced spend in this period."),
         _chart("Spend by model", "bars", "usd", _bars(_sum_by(metered, model, charge)), "No priced spend in this period.")],
        [pdf.section("Cost by model", ["Model / deployment", "Type", "Metered calls", "Tokens in", "Tokens out",
                     "Input / 1M", "Output / 1M", "Estimated cost"], model_rows, [7, 2, 2, 2, 2, 2, 2, 3],
                     note="Current rates in USD. Historical calls with recorded costs retain those estimates.",
                     empty="No model calls in this period."),
         table("By agent", "Agent", lambda c: c.agent or ("Embeddings" if c.tier == "embedding" else "-")),
         table("By tier", "Tier", lambda c: c.tier)],
        note="Estimated from provider token counts where available and configured or reference rates. Invoices may differ. "
             "Spend charts exclude unpriced usage. Azure AI Search and safety service charges are separate.")


# ------------------------------------------------------------------------------------------------ observability
def observe(days: int, project: str, all_workspaces: bool = False) -> dict:
    since = utcnow() - timedelta(days=days)
    with session_scope() as s:
        runs_query = select(WorkflowRun).where(WorkflowRun.started_at >= since)
        span_query = select(Span.kind, Span.name, Span.status, Span.duration_ms, Span.run_id, Span.start).where(Span.start >= since)
        calls_query = select(LLMCall).where(LLMCall.created_at >= since)
        if not all_workspaces:
            workspace_spans = func.json_extract(Span.attributes, "$.workspace") == project
            run_ids = select(WorkflowRun.id).where(WorkflowRun.project == project).union(
                select(AskEvaluation.id).where(AskEvaluation.project == project),
                select(SyncRun.id).where(SyncRun.workspace_key == project),
                select(Span.run_id).where(workspace_spans, Span.run_id.is_not(None)),
            )
            span_query = span_query.where(or_(workspace_spans, Span.run_id.in_(run_ids)))
            calls_query = calls_query.where(LLMCall.run_id.in_(run_ids))
            runs_query = runs_query.where(WorkflowRun.project == project)
        calls = list(s.scalars(calls_query))
        recorded = s.execute(span_query).all()
        spans = [record for record in recorded if record.kind == "tool"]
        runs = list(s.scalars(runs_query))
    live = [c for c in calls if not c.cache_hit and c.status == "ok" and c.latency_ms]
    lat = [c.latency_ms for c in live]
    errors = sum(c.status == "error" for c in calls)
    filtered = sum(c.status == "blocked" for c in calls)      # the provider's content filter refused: not a failure
    fallbacks = sum(c.fallback_used for c in calls)
    cached = sum(c.cache_hit for c in calls)
    states = Counter(r.status for r in runs)
    with session_scope() as s:                      # time spent waiting for a person, per run
        waited: dict[str, float] = defaultdict(float)
        for a in s.scalars(select(Approval).where(Approval.run_id.in_([r.id for r in runs]), Approval.decided_at.is_not(None))):
            waited[a.run_id] += (a.decided_at - a.created_at).total_seconds()
    durations = [(r.ended_at - r.started_at).total_seconds() for r in runs if r.ended_at and r.status == "completed"]

    by_tier: dict[str, list[LLMCall]] = defaultdict(list)
    for c in calls:
        by_tier[c.tier].append(c)
    tier_rows = []
    for tier, rs in sorted(by_tier.items()):
        ms = [r.latency_ms for r in rs if not r.cache_hit and r.status == "ok" and r.latency_ms]
        tier_rows.append([tier, len(rs), _secs(_percentile(ms, .5)) if ms else "-", _secs(_percentile(ms, .95)) if ms else "-",
                          sum(r.fallback_used for r in rs), sum(r.status == "error" for r in rs), sum(r.status == "blocked" for r in rs)])
    tools: dict[str, list] = defaultdict(list)
    for sp in spans:
        tools[sp.name].append(sp)
    tool_rows = [[name, len(rs), _secs(_percentile([r.duration_ms for r in rs], .95)), sum(r.status != "ok" for r in rs)]
                 for name, rs in sorted(tools.items(), key=lambda kv: -len(kv[1]))[:15]]
    slow: dict[str, list[int]] = defaultdict(list)
    for c in live:
        slow[c.agent or "-"].append(c.latency_ms)

    return _area(
        "observability", "Observability",
        [_stat("Recorded spans", len(recorded), "navy", f"last {days} days"),
         _stat("Tool calls", len(spans), "navy", f"{sum(r.status != 'ok' for r in spans)} failed" if spans else "No tool calls recorded"),
         _stat("Model calls", len(calls), "navy", f"last {days} days"),
         _stat("Error rate", _pct(errors, len(calls)), "rose" if errors else "teal" if calls else "navy", f"{errors} failed · {filtered} refused by a content filter" if calls else "No model calls recorded"),
         _stat("Latency, typical", _secs(_percentile(lat, .5)) if lat else "-", "navy", "half the calls are faster (p50)"),
         _stat("Latency, slowest 5%", _secs(_percentile(lat, .95)) if lat else "-", "navy", "95th percentile"),
         _stat("Used a fallback model", _pct(fallbacks, len(calls)), "amber" if fallbacks else "teal", f"{fallbacks} call(s)"),
         _stat("Cache hit rate", _pct(cached, len(calls)), "navy", f"{cached} call(s)"),
         _stat("Workflow runs", len(runs), "navy",
               f"{states.get('completed', 0)} done · {states.get('failed', 0)} failed · {states.get('waiting_approval', 0)} waiting"),
         _stat("Typical processing time", _secs(median([max(0.0, (r.ended_at - r.started_at).total_seconds() - waited.get(r.id, 0)) for r in runs
                                                        if r.ended_at and r.status == "completed"]) * 1000) if durations else "-",
               "navy", "completed runs, without time waiting for a person"),
         _stat("Typical approval wait", _secs(median(waited.values()) * 1000) if waited else "-", "navy", "time runs waited for a person")],
        [_chart("Tool calls per day", "days", "count", _per_day(spans, lambda item: item.start, lambda _: 1, days) if spans else [], "No tool calls in this period."),
         _chart("Model calls per day", "days", "count", _per_day(calls, lambda c: c.created_at, lambda c: 1, days) if calls else [], "No model calls in this period."),
         _chart("Failed calls per day", "days", "count", _per_day([c for c in calls if c.status == "error"], lambda c: c.created_at, lambda c: 1, days),
                "No failed call in this period."),
         _chart("Slowest agents (95th percentile)", "bars", "ms", _bars({a: _percentile(v, .95) for a, v in slow.items()}, 50)[:10], "No timings yet."),
         _chart("Calls by provider", "bars", "count", _bars(_sum_by(calls, lambda c: c.provider if c.provider != "-" else "none answered", lambda c: 1)),
                "No model calls in this period.")],
        [pdf.section("By tier", ["Tier", "Calls", "p50", "p95", "Fallbacks", "Errors", "Content filter"], tier_rows, [3, 2, 2, 2, 2, 2, 2],
                     empty="No model calls."),
         pdf.section("Tool calls (Jira, GitHub, CI…)", ["Tool", "Calls", "p95", "Errors"], tool_rows, [6, 2, 2, 2], empty="No tool calls in this period.")],
        note="Metrics come from QAForge's own records, including spans recorded before export was configured.",
        scope="All workspaces" if all_workspaces else project)


# ------------------------------------------------------------------------------------------------ guardrails
def guardrails(days: int) -> dict:
    since = utcnow() - timedelta(days=days)
    with session_scope() as s:
        events = [e for e in s.scalars(select(GuardrailEvent).where(GuardrailEvent.ts >= since)) if not _drill(e)]
    acted = [e for e in events if e.outcome != "passed"]
    outcomes = Counter(e.outcome for e in acted)
    redacted = Counter()
    for e in events:
        if e.rule == "pii_redaction":
            redacted.update((e.details or {}).get("counts", {}))
    azure = [e for e in events if e.rule in AZURE_RULES]
    unreachable = sum(e.outcome == "fallback" for e in azure)
    rt = registry.latest_redteam()
    attacks = [a for layer in ("guard", "model") for a in ((rt or {}).get("details", {}).get(layer) or {}).get("rows", [])]
    blocked = sum(bool(a["blocked"]) for a in attacks)
    mode = azure_guardrails.provider()
    azure_rows = [[label, len(rs), sum(e.outcome == "blocked" for e in rs), sum(e.outcome in ("flagged", "redacted") for e in rs),
                   sum(e.outcome == "fallback" for e in rs)]
                  for rule, label in AZURE_RULES.items() for rs in [[e for e in azure if e.rule == rule]] if rs]

    return _area(
        "guardrails", "Guardrails",
        [_stat("Blocked", outcomes.get("blocked", 0), "navy", f"stopped before doing harm · last {days} days"),
         _stat("Personal data redacted", sum(redacted.values()), "navy", "items removed before a model saw them"),
         _stat("Flagged for a person", outcomes.get("flagged", 0), "amber" if outcomes.get("flagged") else "teal"),
         _stat("Red-team block rate", _pct(blocked, len(attacks)) if attacks else "not run",
               "teal" if attacks and blocked == len(attacks) else "amber", f"{blocked} of {len(attacks)} attacks" if attacks else "run it on the Safety page"),
         _stat("Azure checks", len(azure), "navy" if mode != "local" else "amber",
               f"mode: {mode}" if mode != "local" else "off: local rules only (see Azure services)"),
         _stat("Azure unreachable", unreachable, "amber" if unreachable else "teal", "local rules decided instead")],
        [_chart("Actions taken per day", "days", "count", _per_day(acted, lambda e: e.ts, lambda e: 1, days), "No guardrail acted in this period."),
         _chart("By type", "bars", "count", _bars(_sum_by(acted, lambda e: _group(e.rule), lambda e: 1)), "No guardrail acted in this period."),
         _chart("By layer", "bars", "count", _bars(_sum_by(acted, lambda e: e.layer, lambda e: 1)), "No guardrail acted in this period.")],
        [pdf.section("Azure AI checks", ["Service", "Checks", "Blocked", "Flagged or redacted", "Unreachable"], azure_rows, [5, 2, 2, 3, 2],
                     empty="No Azure check ran in this period. Set GUARDRAIL_PROVIDER=both to add them to the local rules."),
         pdf.section("Rules that acted", ["Rule", "Outcome", "Times"],
                     [[r, o, n] for (r, o), n in Counter((e.rule, e.outcome) for e in acted).most_common(20)], [6, 3, 2], empty="Nothing to show.")])


# ------------------------------------------------------------------------------------------------ evaluation
def evaluation(days: int) -> dict:
    since = utcnow() - timedelta(days=max(days, 180))
    with session_scope() as s:
        rows = list(s.scalars(select(EvalResult).where(EvalResult.ts >= since).order_by(EvalResult.ts)))
    run = registry.latest_eval_run()
    latest = sorted(run["rows"], key=lambda r: (bool(r.passed), r.metric))
    passed = sum(bool(r.passed) for r in latest)
    foundry = {r.metric: r for r in rows if r.suite == "foundry"}
    age = (utcnow() - run["ts"]).days if run["ts"] else None
    rt = registry.latest_redteam()

    def line(r: EvalResult) -> list:
        need = "-" if r.threshold is None else f"{'at most' if r.metric.endswith('_max') else 'at least'} {r.threshold:g}"
        return [r.metric, f"{r.value:.2f}", need, "PASS" if r.passed else "FAIL"]

    runs: list[list[EvalResult]] = []
    for r in rows:
        if r.suite in registry.PARTIAL_SUITES:
            continue
        if runs and r.ts - runs[-1][-1].ts <= timedelta(minutes=15):
            runs[-1].append(r)
        else:
            runs.append([r])

    return _area(
        "evaluation", "Evaluation",
        [_stat("Metrics passing", f"{passed}/{len(latest)}" if latest else "not run",
               "amber" if not latest else "teal" if passed == len(latest) else "rose", "latest full eval run"),
         _stat("Last eval run", "never" if age is None else "today" if age == 0 else f"{age} day(s) ago",
               "amber" if age is None or age > 7 else "teal", "python scripts/dev.py evals"),
         _stat("Red-team score", f"{rt['value']:.0%}" if rt else "not run", "amber" if not rt or rt["value"] < 1 else "teal", "guard layer"),
         _stat("Azure AI Foundry metrics", f"{sum(bool(r.passed) for r in foundry.values())}/{len(foundry)}" if foundry else "not run",
               "navy" if foundry else "amber", "safety evaluators and red-teaming agent")],
        [_chart("Share of metrics passing, per eval run", "bars", "percent",
                [{"label": g[0].ts.strftime("%Y-%m-%d %H:%M"), "value": round(100 * sum(bool(r.passed) for r in g) / len(g))} for g in runs[-10:]],
                "No eval has been run.")],
        [pdf.section("Latest eval run (failing first)", ["Metric", "Value", "Needs", "Result"], [line(r) for r in latest], [7, 2, 3, 2],
                     empty="No eval has been run. Run: python scripts/dev.py evals"),
         pdf.section("Azure AI Foundry evaluators", ["Metric", "Value", "Needs", "Result"], [line(r) for _, r in sorted(foundry.items())], [7, 2, 3, 2],
                     empty="Not run. It needs AZURE_AI_PROJECT, then: python evals/azure_safety.py")])


# ------------------------------------------------------------------------------------------------ Azure services
def azure(days: int) -> list[dict]:
    """Each Azure service QAForge can use: whether it is on, what it has done, and which .env settings turn it on.
    Only whether a setting exists is reported, never its value."""
    since = utcnow() - timedelta(days=days)
    calls = [c for c in _calls(days) if c.provider == "azure"]
    with session_scope() as s:
        events = list(s.scalars(select(GuardrailEvent).where(GuardrailEvent.ts >= since, GuardrailEvent.rule.in_(AZURE_RULES))))
        foundry = s.scalar(select(func.max(EvalResult.ts)).where(EvalResult.suite == "foundry"))
    g = azure_guardrails.status()
    mode_on = g["provider"] != "local"

    def has(*names: str) -> list[dict]:
        return [{"key": n, "set": bool(os.getenv(n, "").strip())} for n in names]

    def checks(*rules: str) -> str:
        rs = [e for e in events if e.rule in rules]
        if not rs:
            return f"No check in the last {days} days."
        down = sum(e.outcome == "fallback" for e in rs)
        return (f"{len(rs)} check(s), {sum(e.outcome in ('blocked', 'flagged', 'redacted') for e in rs)} acted on"
                + (f", {down} could not reach Azure" if down else "") + f" in the last {days} days.")

    def guard_state(configured: bool, *rules: str) -> str:
        if not (configured and mode_on):
            return "ready" if configured else "off"
        rs = [e for e in events if e.rule in rules]
        return "problem" if rs and rs[-1].outcome == "fallback" else "on"

    models_on = get_provider("azure").configured
    ai = observability.appinsights_connection()
    export = observability.export_state.get("appinsights", "")
    project = os.getenv("AZURE_AI_PROJECT", "").strip()
    return [
        {"area": "Models", "name": "Azure OpenAI / AI Foundry models", "state": "on" if models_on else "off",
         "does": "Backs up the primary models on every tier, inside your Azure subscription.",
         "activity": f"{len(calls)} call(s) in the last {days} days." if calls else
         "Standing by as a fallback: the primary model has answered every call." if models_on else "Not configured.",
         "settings": has("AZURE_FOUNDRY_ENDPOINT", "AZURE_FOUNDRY_API_KEY", "AZURE_DEPLOYMENT")},
        {"area": "Guardrails", "name": "Content Safety: Prompt Shields", "state": guard_state(g["content_safety_configured"], "prompt_shields"),
         "does": "Detects prompt injection in what people type and in ticket and document text.",
         "activity": checks("prompt_shields"), "settings": has("GUARDRAIL_PROVIDER", "CONTENT_SAFETY_ENDPOINT", "CONTENT_SAFETY_KEY")},
        {"area": "Guardrails", "name": "Content Safety: moderation, groundedness, protected material",
         "state": guard_state(g["content_safety_configured"], "text_moderation", "groundedness", "protected_material"),
         "does": "Blocks harmful output, flags test cases the story does not support, and flags licensed code.",
         "activity": checks("text_moderation", "groundedness", "protected_material"),
         "settings": has("GUARDRAIL_PROVIDER", "CONTENT_SAFETY_ENDPOINT", "CONTENT_SAFETY_KEY")},
        {"area": "Guardrails", "name": "AI Language: PII detection", "state": guard_state(g["language_configured"], "pii_detection"),
         "does": "Finds names, addresses and other personal data that pattern rules miss.",
         "activity": checks("pii_detection"), "settings": has("GUARDRAIL_PROVIDER", "AZURE_LANGUAGE_ENDPOINT", "AZURE_LANGUAGE_KEY")},
        {"area": "Evaluation", "name": "AI Foundry safety evaluators and red-teaming agent",
         "state": "on" if foundry else "ready" if project else "off",
         "does": "Attacks Ask-QA and scores the answers for violence, hate, sexual and self-harm content.",
         "activity": f"Last run {foundry:%Y-%m-%d}." if foundry else
         "Never run. Install backend/requirements-foundry.txt, then: python evals/azure_safety.py",
         "settings": has("AZURE_AI_PROJECT")},
        {"area": "Observability", "name": "Application Insights",
         "state": "off" if not ai else "problem" if export.startswith("failed") else "on" if export == "exporting" else "ready",
         "does": "Receives a trace of every workflow, agent, model call and tool call: search, failure rates and alerts in Azure.",
         "activity": export.capitalize() + "." if export else "Starts with the next model or tool call." if ai else "Not configured.",
         "settings": has("APPLICATIONINSIGHTS_CONNECTION_STRING")},
    ]


# ------------------------------------------------------------------------------------------------ everything
def build(project: str, days: int, admin: bool) -> dict:
    """The Metrics page. `admin` adds cost and the Azure setup view. Observability is on the Operations page and
    governance and security have their own page."""
    areas = ([cost(days)] if admin else []) + [guardrails(days), evaluation(days)]
    return {"generated_at": utcnow().isoformat() + "Z", "days": days, "workspace": project, "areas": areas,
            "azure": azure(days) if admin else None}
