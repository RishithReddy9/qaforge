"""Registry and change control for everything that shapes the AI's behaviour: prompts, agent specs, the model/tier file,
the tool registry (approval lists), the governance policy, the eval gate and the golden sets.

* First sight of an artifact records a baseline (approved as-is).
* A later edit is detected by content hash and becomes a PENDING change with a diff.
* A release is not READY while changes are pending. In production a change can only be approved after a passing eval run.
New tables only: nothing here alters existing tables, so existing databases keep working."""
from __future__ import annotations

import difflib
import hashlib
from pathlib import Path
from typing import Optional

from sqlalchemy import select

from app.core.config import ROOT_DIR, settings
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import ChangeEvidence, ChangeRecord, EvalResult, RegistryItem
from app.db.session import session_scope
from app.governance.policy import is_production, policy, policy_path

APP = Path(__file__).resolve().parents[1]
# Rows from these suites are written on their own (Safety page "Run red-team now", nightly Foundry job): not an eval run.
PARTIAL_SUITES = ("safety", "foundry")


def artifacts() -> list[dict]:
    out: list[dict] = []

    def add(kind: str, p: Path, name: str = "") -> None:
        if p.exists() and p.is_file():
            out.append({"kind": kind, "name": name or p.stem if kind in ("prompt", "agent_spec") else name or p.name, "path": p})

    for p in sorted((APP / "agents" / "prompts").glob("*.md")):
        add("prompt", p)
    for p in sorted((APP / "agents" / "specs").glob("*.yaml")):
        add("agent_spec", p)
    add("model_config", APP / "llm" / "models.yaml")
    add("tool_registry", APP / "mcp_client" / "servers.yaml")
    add("policy", policy_path(), "policy.yaml")
    add("eval_gate", ROOT_DIR / "evals" / "thresholds.yaml")
    add("eval_gate", ROOT_DIR / "evals" / "score_contracts.py")
    add("guardrails", APP / "safety" / "nemo.py")
    for p in sorted((ROOT_DIR / "evals" / "golden").glob("*.json")):
        add("golden_set", p)
    ctx = Path(settings.project_context_file) if settings.project_context_file else ROOT_DIR / "project_context.yaml"
    add("project_context", ctx, "project_context.yaml")
    return out


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")     # same hash on Windows and Linux checkouts


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def latest_eval_run() -> dict:
    """The most recent FULL eval run: the rows written within 15 minutes of the newest quality-metric row. A red-team run on
    its own does not count, so it cannot stand in for the evals."""
    from datetime import timedelta
    with session_scope() as s:
        newest = s.scalar(select(EvalResult.ts).where(EvalResult.suite.notin_(PARTIAL_SUITES)).order_by(EvalResult.ts.desc()).limit(1))
        if newest is None:
            return {"ts": None, "rows": [], "passed": False}
        rows = list(s.scalars(select(EvalResult).where(EvalResult.ts >= newest - timedelta(minutes=15),
                                                       EvalResult.ts <= newest + timedelta(minutes=1), EvalResult.suite != "foundry")))
    return {"ts": newest, "rows": rows, "passed": all(r.passed for r in rows)}


def eval_evidence(since=None, run: Optional[dict] = None) -> dict:
    """The latest eval run as plain data. `since` is when a change was made: evals that ran before it prove nothing about it."""
    run = run or latest_eval_run()
    rows = sorted(run["rows"], key=lambda r: r.metric)
    after = bool(run["ts"] and since and run["ts"] >= since)
    return {"eval_ts": run["ts"].isoformat() + "Z" if run["ts"] else None, "ran_after_change": after,
            "total": len(rows), "passed": sum(bool(r.passed) for r in rows), "all_passed": bool(rows) and run["passed"],
            "failing": [r.metric for r in rows if not r.passed],
            "metrics": [{"metric": r.metric, "value": r.value, "threshold": r.threshold, "passed": r.passed} for r in rows]}


def latest_redteam() -> Optional[dict]:
    """The newest red-team result, from the eval run or from the Safety page, whichever is later."""
    with session_scope() as s:
        row = s.scalar(select(EvalResult).where(EvalResult.metric == "safety.redteam_guard_block_rate").order_by(EvalResult.ts.desc()).limit(1))
        if row is None:
            return None
        return {"ts": row.ts.isoformat() + "Z", "value": row.value, "details": (row.details or {}).get("_details.redteam", {})}


def _summary(ev: Optional[dict]) -> Optional[dict]:
    return {k: v for k, v in ev.items() if k != "metrics"} if ev else None


def sync_registry(user: str = "system") -> dict:
    new = changed = unchanged = reverted = 0
    with session_scope() as s:
        for a in artifacts():
            text = _read(a["path"])
            h = _hash(text)
            item = s.scalar(select(RegistryItem).where(RegistryItem.kind == a["kind"], RegistryItem.name == a["name"]))
            if item is None:
                s.add(RegistryItem(kind=a["kind"], name=a["name"], content=text, content_hash=h, approved_hash=h,
                                   approved_by="baseline", approved_at=utcnow()))
                s.add(ChangeRecord(kind=a["kind"], name=a["name"], new_hash=h, new_content=text, status="baseline",
                                   decided_by="baseline", decided_at=utcnow(), note="first seen"))
                new += 1
            elif item.content_hash != h:
                s.add(ChangeRecord(kind=a["kind"], name=a["name"], old_hash=item.content_hash, new_hash=h,
                                   old_content=item.content, new_content=text, status="pending"))
                item.content, item.content_hash, item.version, item.updated_at = text, h, item.version + 1, utcnow()
                changed += 1
                if h == item.approved_hash:          # edited back to the approved text: nothing left to approve
                    for c in s.scalars(select(ChangeRecord).where(ChangeRecord.kind == a["kind"], ChangeRecord.name == a["name"],
                                                                 ChangeRecord.status == "pending")):
                        c.status, c.decided_by, c.decided_at, c.note = "reverted", "system", utcnow(), "restored to the approved text"
                    reverted += 1
            else:
                unchanged += 1
    if changed:
        audit(user, "governance_changes_detected", "registry", {"changed": changed})
    return {"new": new, "changed": changed, "unchanged": unchanged, "reverted": reverted}


def list_registry() -> list[dict]:
    with session_scope() as s:
        items = list(s.scalars(select(RegistryItem).order_by(RegistryItem.kind, RegistryItem.name)))
        pend = {(c.kind, c.name) for c in s.scalars(select(ChangeRecord).where(ChangeRecord.status == "pending"))}
        return [{"id": i.id, "kind": i.kind, "name": i.name, "version": i.version, "hash": i.content_hash[:12],
                 "approved": i.approved_hash == i.content_hash, "pending_change": (i.kind, i.name) in pend,
                 "approved_by": i.approved_by, "updated_at": i.updated_at.isoformat()} for i in items]


def _stored_evidence(s, change_id: str) -> Optional[dict]:
    row = s.scalar(select(ChangeEvidence).where(ChangeEvidence.change_id == change_id).order_by(ChangeEvidence.ts.desc()).limit(1))
    return row.evidence if row else None


def list_changes(status: Optional[str] = None, limit: int = 200) -> list[dict]:
    """Pending changes carry the evidence as it stands now; decided ones carry what was recorded at the decision."""
    run = latest_eval_run()
    with session_scope() as s:
        q = select(ChangeRecord).where(ChangeRecord.status != "baseline").order_by(ChangeRecord.ts.desc()).limit(limit)
        if status:
            q = select(ChangeRecord).where(ChangeRecord.status == status).order_by(ChangeRecord.ts.desc()).limit(limit)
        return [{"id": c.id, "ts": c.ts.isoformat(), "kind": c.kind, "name": c.name, "status": c.status,
                 "decided_by": c.decided_by, "decided_at": c.decided_at.isoformat() if c.decided_at else None,
                 "note": c.note, "eval_ok": c.eval_ok,
                 "evidence": _summary(eval_evidence(c.ts, run) if c.status == "pending" else _stored_evidence(s, c.id)),
                 "old_hash": (c.old_hash or "")[:12], "new_hash": c.new_hash[:12]} for c in s.scalars(q)]


def change_diff(change_id: str) -> dict:
    run = latest_eval_run()
    with session_scope() as s:
        c = s.get(ChangeRecord, change_id)
        if c is None:
            raise KeyError(change_id)
        diff = "".join(difflib.unified_diff(c.old_content.splitlines(True), c.new_content.splitlines(True),
                                            f"{c.name} (approved)", f"{c.name} (changed)", n=2))
        evidence = eval_evidence(c.ts, run) if c.status == "pending" else _stored_evidence(s, c.id)
        return {"id": c.id, "kind": c.kind, "name": c.name, "status": c.status, "diff": diff[:60000], "evidence": evidence}


def decide_change(change_id: str, user: str, approve: bool, note: str = "") -> dict:
    run = latest_eval_run()
    with session_scope() as s:
        c = s.get(ChangeRecord, change_id)
        if c is None:
            raise KeyError(change_id)
        if c.status != "pending":
            raise ValueError(f"Change already {c.status}")
        evidence = eval_evidence(c.ts, run)
        eval_ok = evidence["ran_after_change"] and evidence["all_passed"]
        if approve and is_production() and policy().get("production_requirements", {}).get("require_eval_before_change_approval") and not eval_ok:
            raise PermissionError("production policy: run the evals after this change and make them pass before approving it")
        c.status, c.decided_by, c.decided_at, c.note, c.eval_ok = ("approved" if approve else "rejected"), user, utcnow(), note, eval_ok
        s.add(ChangeEvidence(change_id=c.id, evidence=evidence))
        item = s.scalar(select(RegistryItem).where(RegistryItem.kind == c.kind, RegistryItem.name == c.name))
        if approve and item is not None:
            item.approved_hash, item.approved_by, item.approved_at = c.new_hash, user, utcnow()
            for other in s.scalars(select(ChangeRecord).where(ChangeRecord.kind == c.kind, ChangeRecord.name == c.name,
                                                             ChangeRecord.status == "pending", ChangeRecord.ts <= c.ts)):
                if other.id == c.id:
                    continue
                other.status, other.decided_by, other.decided_at, other.note = "approved", user, utcnow(), f"covered by {c.id}"
                s.add(ChangeEvidence(change_id=other.id, evidence=evidence))
        kind, name = c.kind, c.name
    audit(user, "governance_change_approved" if approve else "governance_change_rejected", f"{kind}:{name}",
          {"change": change_id, "eval_ok": eval_ok, "eval_ts": evidence["eval_ts"],
           "evals": f"{evidence['passed']}/{evidence['total']}", "note": note[:200]})
    return {"ok": True, "status": "approved" if approve else "rejected", "eval_ok": eval_ok}


def pending_count() -> int:
    with session_scope() as s:
        return len(list(s.scalars(select(ChangeRecord.id).where(ChangeRecord.status == "pending"))))
