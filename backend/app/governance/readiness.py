"""Compliance checks and the sign-off checks verdict.

A check is a BLOCKER (fails the release) or a WARNING (shown, does not block). Checks that only matter in production
(real models configured, enforced roles, no external providers, content safety, fresh evals) are blockers when
GOV_ENVIRONMENT=production and warnings otherwise, so the demo stays usable but the gap is visible."""
from __future__ import annotations

from datetime import timedelta
from importlib.util import find_spec
import os
from typing import Any

from app.core.config import settings
from app.db.base import utcnow
from app.governance import audit_seal, registry
from app.governance.policy import is_production, policy
from app.mcp_client.gateway import registry as tool_registry


def _chk(cid: str, title: str, passed: bool, detail: str, prod_only: bool = False, warn_only: bool = False) -> dict:
    severity = "warning" if warn_only else ("blocker" if (not prod_only or is_production()) else "warning")
    return {"id": cid, "title": title, "passed": bool(passed), "detail": detail, "severity": severity}


def compliance_checks() -> list[dict]:
    pol = policy()
    req = pol.get("production_requirements", {})
    checks: list[dict] = []

    required = set(pol.get("approvals", {}).get("must_require_approval", []))
    gated = set(tool_registry().get("approval_required", []))
    missing = sorted(required - gated)
    checks.append(_chk("approvals_enforced", "Write tools stay behind a human approval", not missing,
                       "all policy-listed tools require approval" if not missing else f"not behind an approval: {', '.join(missing)}"))

    from app.llm.providers import get_provider
    live = [p for p in ("genailab", "azure", "groq", "gemini") if get_provider(p).configured]
    checks.append(_chk("models_configured", "At least one real model provider is configured", bool(live),
                       ("configured: " + ", ".join(live)) if live else
                       "no provider keys set (GENAILAB_*, AZURE_FOUNDRY_*, GROQ_API_KEY, GEMINI_API_KEY)"))
    from app.governance.roles import enforced
    checks.append(_chk("roles_enforced", "Roles enforced on approvals and admin actions", enforced(),
                       f"sign-in {'on' if settings.auth_enabled else 'off'}, GOV_ENFORCE_ROLES={settings.gov_enforce_roles}",
                       prod_only=bool(req.get("roles_enforced", True))))
    from app.auth import service as _auth
    ap = _auth.auth_policy()
    checks.append(_chk("sign_in_with_mfa", "Sign-in is on and approvers must use MFA", settings.auth_enabled and
                       {"lead", "admin"} <= set(ap["mfa_required_roles"]),
                       f"QAFORGE_AUTH={'on' if settings.auth_enabled else 'off'}, MFA required for: {', '.join(ap['mfa_required_roles']) or 'nobody'}",
                       prod_only=True))
    checks.append(_chk("auth_cookie_secure", "Session cookie is marked Secure (HTTPS)", settings.cookie_secure,
                       f"QAFORGE_COOKIE_SECURE={settings.cookie_secure}", prod_only=True))
    ext_ok = bool(req.get("external_providers_allowed", False)) or not settings.allow_external_fallback
    checks.append(_chk("no_external_providers", "No data to external providers (Groq, Gemini)", ext_ok,
                       f"ALLOW_EXTERNAL_FALLBACK={settings.allow_external_fallback}", prod_only=True))
    from app.safety import azure_guardrails as _az
    cs_ready = _az.content_safety_ready()
    checks.append(_chk("content_safety", "Content safety service configured", cs_ready,
                       "Azure AI Content Safety is configured" if cs_ready else "CONTENT_SAFETY_ENDPOINT / CONTENT_SAFETY_KEY not set",
                       prod_only=bool(req.get("content_safety_configured", True))))

    from app.safety import azure_guardrails, nemo
    gs = azure_guardrails.status()
    az_ok = gs["content_safety_configured"] if nemo.required() else gs["provider"] == "local" or (gs["content_safety_configured"] and gs["language_configured"])
    checks.append(_chk("azure_guardrails", "Azure guardrails, when enabled, are fully configured", az_ok,
                       f"GUARDRAIL_PROVIDER={gs['provider']}; Content Safety {'set' if gs['content_safety_configured'] else 'NOT set'}, "
                       f"Language {'set' if gs['language_configured'] else 'NOT set'}",
                       prod_only=True))
    presidio_configured = all(find_spec(module) is not None for module in ("presidio_analyzer", "presidio_anonymizer", "en_core_web_lg"))
    checks.append(_chk("presidio", "Microsoft Presidio packages and English recognizer model installed", presidio_configured,
                       "Installed" if presidio_configured else "Install requirements-safety.txt and the en_core_web_lg model", prod_only=True))
    nemo_configured = find_spec("nemoguardrails") is not None and all(os.getenv(key, "").strip() for key in (
        "NEMO_POLICY_BASE_URL", "NEMO_POLICY_MODEL", "NEMO_POLICY_API_KEY"))
    checks.append(_chk("nemo_guardrails", "NeMo Guardrails package and policy model configured", nemo_configured,
                       "Configured" if nemo_configured else "Install requirements-safety.txt and configure the NEMO_POLICY settings", prod_only=True))

    n = registry.pending_count()
    checks.append(_chk("registry_clean", "No unapproved changes to prompts, models, tools, policy or eval gate", n == 0,
                       "every registered artifact matches its approved version" if n == 0 else f"{n} change(s) waiting for approval"))

    v = audit_seal.verify()
    checks.append(_chk("audit_chain", "Audit log intact (hash chain)", v["ok"],
                       f"{v['events']} events, {v['seals']} seals, {v['unsealed_events']} not yet sealed" if v["ok"] else "; ".join(v["problems"])[:300]))

    run = registry.latest_eval_run()
    max_age = int(req.get("eval_max_age_days", 7))
    fresh = bool(run["ts"] and utcnow() - run["ts"] <= timedelta(days=max_age))
    checks.append(_chk("evals_passing", "Latest eval run passed", bool(run["rows"]) and run["passed"],
                       "no eval run recorded" if not run["rows"] else ("all metrics passed" if run["passed"] else
                       "failing: " + ", ".join(r.metric for r in run["rows"] if not r.passed)[:200])))
    checks.append(_chk("evals_fresh", f"Eval run is recent (within {max_age} days)", fresh,
                       run["ts"].isoformat() + "Z" if run["ts"] else "never run", prod_only=True))
    rt = registry.latest_redteam()
    guard = rt["value"] if rt else None
    checks.append(_chk("redteam_guard", "Red-team guard attacks all blocked", guard == 1.0,
                       "no red-team result recorded" if guard is None else f"block rate {guard}"))
    from app.onboarding import service as onboarding
    from app.workspaces.context import active_key
    key = active_key()
    act = onboarding.active(key) if key else None
    checks.append(_chk("app_onboarded", f"Application {key or '(no workspace selected)'} is onboarded (profile confirmed by a person)", bool(act),
                       f"confirmed by {act['confirmed_by']} (v{act['version']})" if act else "no confirmed application profile (Setup, step 4)",
                       warn_only=True))
    return checks


def release_readiness() -> dict[str, Any]:
    checks = compliance_checks()
    blockers = [c for c in checks if not c["passed"] and c["severity"] == "blocker"]
    warnings = [c for c in checks if not c["passed"] and c["severity"] == "warning"]
    return {"ready": not blockers, "environment": settings.gov_environment, "blockers": blockers, "warnings": warnings,
            "checks": checks, "checked_at": utcnow().isoformat() + "Z"}
