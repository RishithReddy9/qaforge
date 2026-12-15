"""Everything the Governance & security page needs in one call: is it fit to release, what is stopping it and how to fix
it, which controls are in force, and the audit trail."""
from __future__ import annotations

import csv
import io
import json
from datetime import timedelta

from sqlalchemy import func, or_, select

from app.agents.registry import list_specs
from app.core.config import settings
from app.db.base import utcnow
from app.db.models import Approval, AuditEvent, WorkflowRun
from app.db.session import session_scope
from app.governance import audit_seal, registry
from app.governance.policy import policy
from app.governance.readiness import release_readiness
from app.governance.roles import enforced
from app.mcp_client.gateway import registry as tool_registry

# check id -> (area, how to fix it, where in the app to go; "" = a setting on the server)
GUIDE: dict[str, tuple[str, str, str]] = {
    "approvals_enforced": ("Change control", "Put the listed tools back under approval_required in servers.yaml.", ""),
    "registry_clean": ("Change control", "Review each pending change and approve or reject it.", "/governance#changes"),
    "app_onboarded": ("Change control", "Describe the application and have a lead confirm it.", "/connections#describe"),
    "roles_enforced": ("Access", "Set GOV_ENFORCE_ROLES=true and keep sign-in on.", ""),
    "sign_in_with_mfa": ("Access", "Set QAFORGE_AUTH=on and require MFA for lead and admin in policy.yaml.", ""),
    "auth_cookie_secure": ("Access", "Serve QAForge over HTTPS and set QAFORGE_COOKIE_SECURE=true.", ""),
    "audit_chain": ("Access", "The audit log was altered. Compare it with your last backup before sealing again.", "/governance#audit"),
    "models_configured": ("Data and safety", "Add a model provider key to .env.", "/connections"),
    "no_external_providers": ("Data and safety", "Set ALLOW_EXTERNAL_FALLBACK=false so nothing goes to Groq or Gemini.", ""),
    "content_safety": ("Data and safety", "Set CONTENT_SAFETY_ENDPOINT and CONTENT_SAFETY_KEY.", "/metrics#azure"),
    "azure_guardrails": ("Data and safety", "Set both Content Safety and AI Language, or GUARDRAIL_PROVIDER=local.", "/metrics#azure"),
    "presidio": ("Data and safety", "pip install -r backend/requirements-safety.txt, then python -m spacy download en_core_web_lg.", ""),
    "nemo_guardrails": ("Data and safety", "pip install -r backend/requirements-safety.txt and set NEMO_POLICY_BASE_URL, "
                        "NEMO_POLICY_MODEL and NEMO_POLICY_API_KEY in .env.", ""),
    "evals_passing": ("Quality evidence", "Run the evals and fix what fails: python scripts/dev.py evals", "/evals"),
    "evals_fresh": ("Quality evidence", "Run the evals again: python scripts/dev.py evals", "/evals"),
    "redteam_guard": ("Quality evidence", "Run the red team on the Safety page and fix any attack that gets through.", "/safety"),
}
GATES = {"clarify": "Answer questions about a story", "review": "Add test cases to the library", "bug": "File a bug in Jira",
         "low_confidence": "Decide an uncertain failure", "heal": "Change test code (self-healing)",
         "automation": "Commit generated automation", "publish_pr": "Push a branch and open a pull request",
         "quarantine": "Skip a flaky test", "analysis_comment": "Post the analysis comment in Jira"}


def readiness() -> dict:
    out = release_readiness()
    for c in out["checks"]:
        area, fix, href = GUIDE.get(c["id"], ("Other", "", ""))
        c.update(area=area, fix=fix, href=href)
    return out


def controls() -> dict:
    p = policy()
    roles = p.get("roles", {})
    auth = p.get("auth", {})
    two = set(roles.get("four_eyes_gates", []))
    return {
        "enforced": enforced(),
        "gates": [{"gate": g, "label": label, "roles": roles.get("gate_permissions", {}).get(g, []), "second_person": g in two}
                  for g, label in GATES.items()],
        "permissions": [{"label": label, "roles": roles.get(key, [])} for key, label in (
            ("governance_approvers", "Approve changes to prompts, models, tools and policy"),
            ("release_approvers", "Sign off a release and check impact analyzer"),
            ("onboarding_approvers", "Confirm an application profile"),
            ("admin_actions", "Stop agents, manage users, seal the audit log, run retention"))],
        "write_tools": sorted(tool_registry().get("approval_required", [])),
        "agents": [{"agent": s.agent} for s in list_specs()],
        "sign_in": [["Sign-in", "on" if settings.auth_enabled else "off"],
                    ["Roles that must use MFA", ", ".join(auth.get("mfa_required_roles", [])) or "none"],
                    ["Session length", f"{auth.get('session_hours', '-')} hours"],
                    ["Signed out when idle for", f"{auth.get('idle_minutes', '-')} minutes"],
                    ["Minimum password length", str(auth.get("password_min_length", "-"))],
                    ["Account locks after", f"{auth.get('max_failed_logins', '-')} failed sign-ins, for {auth.get('lockout_minutes', '-')} minutes"]],
        "retention": [[k.replace("_", " "), "kept forever" if v is None else f"{v} days"] for k, v in p.get("retention_days", {}).items()],
        "policy": {"version": str(p.get("version", "")), "owner": p.get("owner", "")},
    }


def dashboard(project: str, days: int = 30) -> dict:
    since = utcnow() - timedelta(days=days)
    ready = readiness()
    chain = audit_seal.verify()
    with session_scope() as s:
        mine = select(WorkflowRun.id).where(WorkflowRun.project == project)
        waiting = s.scalar(select(func.count()).select_from(Approval).where(Approval.run_id.in_(mine), Approval.status == "pending")) or 0

        def count(*actions: str) -> int:
            return s.scalar(select(func.count()).select_from(AuditEvent).where(AuditEvent.ts >= since, AuditEvent.action.in_(actions))) or 0

        failed = count("login_failed", "mfa_failed")
        refused = count("authorization_denied", "authorization_would_deny")
        lockouts = count("account_locked")
    return {"readiness": ready, "controls": controls(),
            "stats": {"passed": sum(c["passed"] for c in ready["checks"]), "checks": len(ready["checks"]),
                      "pending_changes": registry.pending_count(), "approvals_waiting": waiting, "workspace": project,
                      "audit_ok": chain["ok"], "audit_events": chain["events"], "unsealed": chain["unsealed_events"],
                      "failed_sign_ins": failed, "lockouts": lockouts, "role_violations": refused, "days": days}}


# ------------------------------------------------------------------------------------------------ audit trail
def audit_rows(search: str = "", days: int = 30, limit: int = 200) -> list[dict]:
    with session_scope() as s:
        q = select(AuditEvent).where(AuditEvent.ts >= utcnow() - timedelta(days=days))
        word = search.strip()
        if word:
            q = q.where(or_(AuditEvent.actor.contains(word, autoescape=True), AuditEvent.action.contains(word, autoescape=True),
                            AuditEvent.target.contains(word, autoescape=True)))
        rows = s.scalars(q.order_by(AuditEvent.ts.desc()).limit(limit))
        return [{"id": a.id, "ts": a.ts.isoformat() + "Z", "actor": a.actor, "action": a.action, "target": a.target,
                 "run_id": a.run_id, "details": a.details or {}} for a in rows]


def _cell(v: str) -> str:
    """A spreadsheet runs a cell that starts with = + - @ as a formula: neutralise it."""
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def audit_csv(search: str = "", days: int = 90) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["time (UTC)", "who", "action", "target", "run", "details"])
    for r in audit_rows(search, days, 20000):
        w.writerow([_cell(str(x or "")) for x in (r["ts"], r["actor"], r["action"], r["target"], r["run_id"],
                                                  json.dumps(r["details"], ensure_ascii=False))])
    return out.getvalue()
