"""Is QAForge working? (O4, O5)

Background jobs report here after each round; `problems()` turns what went wrong into plain sentences for the web app,
and `report()` is the detail an admin sees."""
from __future__ import annotations

from datetime import timedelta
from typing import Optional

from sqlalchemy import select, text

from app.db.base import utcnow
from app.db.models import GuardrailEvent, LLMCall, SyncRun, WorkflowRun
from app.db.session import session_scope

# job name -> {"ok": bool, "at": datetime, "error": str}; in memory, like the jobs themselves
_jobs: dict[str, dict] = {}
OUTAGE_CALLS = 3                 # this many model calls in a row failing means the models are not answering


def beat(job: str, error: str = "") -> None:
    from app.core.redaction import clean
    _jobs[job] = {"ok": not error, "at": utcnow(), "error": clean(error)[:300]}


def forget(job: str) -> None:
    _jobs.pop(job, None)


def _database() -> str:
    try:
        with session_scope() as s:
            s.execute(text("SELECT 1"))
        return ""
    except Exception as e:  # noqa: BLE001
        return type(e).__name__


def status() -> str:
    """What anyone may ask: is it up. No detail."""
    if _database():
        return "down"
    return "degraded" if any(not j["ok"] for j in _jobs.values()) else "ok"


def report() -> dict:
    from app.connections.store import github_connected, jira_connected
    from app.llm.providers import get_provider
    broken = _database()
    return {"status": status(),
            "database": {"ok": not broken, "detail": broken or "answering"},
            "connections": {"jira": jira_connected(), "github": github_connected(),
                            "models": {name: bool(get_provider(name).configured) for name in ("genailab", "azure", "groq", "gemini")}},
            "jobs": [{"name": name, "ok": j["ok"], "last_run": j["at"].isoformat() + "Z", "error": j["error"]}
                     for name, j in sorted(_jobs.items())]}


def _problem(kind: str, title: str, detail: str, since, href: str = "") -> dict:
    return {"kind": kind, "title": title, "detail": detail[:300], "since": since.isoformat() + "Z" if since else "", "href": href}


def _model_outage() -> Optional[dict]:
    with session_scope() as s:
        recent = list(s.scalars(select(LLMCall).where(LLMCall.created_at >= utcnow() - timedelta(minutes=30),
                                                      LLMCall.cache_hit.is_(False), LLMCall.tier != "embedding")
                                .order_by(LLMCall.created_at.desc()).limit(OUTAGE_CALLS)))
    if len(recent) < OUTAGE_CALLS or any(c.status != "error" for c in recent):
        return None
    return _problem("models", "The AI models are not answering", f"The last {OUTAGE_CALLS} requests failed. {recent[0].error}", recent[-1].created_at)


def problems(project: str) -> list[dict]:
    """What a person in this workspace should know has gone wrong."""
    out: list[dict] = []
    day_ago = utcnow() - timedelta(hours=24)
    with session_scope() as s:
        failed = list(s.scalars(select(WorkflowRun).where(WorkflowRun.project == project, WorkflowRun.status == "failed",
                                                          WorkflowRun.started_at >= utcnow() - timedelta(hours=48))
                                .order_by(WorkflowRun.started_at.desc()).limit(20)))
        # a later success on the same thing means it has been dealt with
        fixed = {(r.workflow, r.subject) for r in s.scalars(select(WorkflowRun).where(
            WorkflowRun.project == project, WorkflowRun.status.in_(["completed", "waiting_approval", "running"])))
            if any(f.workflow == r.workflow and f.subject == r.subject and r.started_at >= f.started_at for f in failed)}
        seen: set[tuple[str, str]] = set()
        for r in failed:
            key = (r.workflow, r.subject)
            if key not in fixed and key not in seen:
                seen.add(key)
                out.append(_problem("work", f"Work on {r.subject} did not finish", r.error, r.started_at, f"/runs/{r.id}"))
        last = s.scalar(select(SyncRun).where(SyncRun.workspace_key == project, SyncRun.status != "running")
                        .order_by(SyncRun.started_at.desc()).limit(1))
        if last is not None and last.status == "failed":
            out.append(_problem("sync", "The last sync from Jira, Confluence or GitHub failed", "; ".join(map(str, last.errors or [])), last.started_at))
        spent = s.scalar(select(GuardrailEvent).where(GuardrailEvent.ts >= day_ago, GuardrailEvent.outcome == "blocked",
                                                      GuardrailEvent.rule.in_(["token_budget", "step_budget", "agent_budget"]))
                         .order_by(GuardrailEvent.ts.desc()).limit(1))
        if spent is not None:
            who = (spent.details or {}).get("agent")
            out.append(_problem("budget", "A usage budget has run out",
                                (f"The daily budget of '{who}' is used up. " if who else "A piece of work used up its budget. ")
                                + "An admin can raise it in AI oversight or Setup.", spent.ts))
    poll = _jobs.get(f"ci_poll:{project}")
    if poll and not poll["ok"]:
        out.append(_problem("polling", "QAForge cannot check GitHub for new results", poll["error"], poll["at"]))
    if outage := _model_outage():
        out.append(outage)
    return out
