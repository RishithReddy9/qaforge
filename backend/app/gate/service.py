"""Release gate service: build the context QAForge knows, assess, store, override."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

import yaml
from sqlalchemy import select

from app.core.config import ROOT_DIR
from app.core.observability import audit
from app.db.models import Defect, GateOverride, GateRun, KnowledgeChunk, QuarantinedTest, TestResult, TestRun
from app.db.session import session_scope
from app.gate import analyzer
from app.governance.policy import policy as gov_policy
from app.governance.roles import person


class GateError(Exception):
    pass


def gate_policy() -> dict:
    return {**analyzer.DEFAULTS, **(gov_policy().get("release_gate") or {})}


def _module_map(project: str) -> dict:
    if os.getenv("GATE_MODULE_MAP"):
        p = Path(os.environ["GATE_MODULE_MAP"])
        return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    from app.rag.ingest import module_map
    return module_map(project)


def _context(project: str, head_sha: str) -> dict:
    from app.services import ops
    mm = _module_map(project)
    with session_scope() as s:
        run = None
        for r in s.scalars(select(TestRun).where(TestRun.project == project).order_by(TestRun.started_at.desc()).limit(50)):
            c = (r.commit or "").strip()
            if c and head_sha and (head_sha.startswith(c) or c.startswith(head_sha[:7])):
                run = r
                break
        ci = {x.test_name: x.status for x in s.scalars(select(TestResult).where(TestResult.test_run_id == run.id))} if run else None
        quarantined = {q.test_name for q in s.scalars(select(QuarantinedTest))}
        bug_modules: dict[str, list[str]] = {}
        for k in s.scalars(select(KnowledgeChunk).where(KnowledgeChunk.project == project, KnowledgeChunk.source_type == "bug")):
            mod = (k.meta or {}).get("module")
            if mod:
                bug_modules.setdefault(mod, []).append(k.source_id)
        open_p1 = len([d for d in s.scalars(select(Defect).where(Defect.project == project, Defect.severity == "P1", Defect.status == "filed"))])
    metrics = ops.compute_metrics(project)
    from app.coverage import service as coverage
    from app.testing import library
    return {"tests": library.summary(project), "coverage": coverage.for_commit(project, head_sha), "module_map": mm, "ci": ci, "quarantined": quarantined, "bug_modules": bug_modules,
            "open_p1": max(open_p1, 0), "readiness": metrics.get("readiness", 100)}


def _override_for(project: str, head_sha: str) -> Optional[GateOverride]:
    with session_scope() as s:
        o = s.scalar(select(GateOverride).where(GateOverride.project == project, GateOverride.head_sha == head_sha).order_by(GateOverride.created_at.desc()))
        if o:
            s.expunge(o)
        return o


def evaluate(project: str, facts: dict, user: str, pr: str = "", base_ref: str = "", head_ref: str = "") -> dict:
    if not isinstance(facts, dict) or "files" not in facts or "head_sha" not in facts:
        raise GateError("facts must come from scripts/qaforge_gate.py (missing files or head_sha)")
    pol = gate_policy()
    a = analyzer.assess(facts, pol, _context(project, facts["head_sha"]))
    ov = _override_for(project, facts["head_sha"]) if a["verdict"] == "BLOCK" and pol["allow_override"] else None
    verdict = "OVERRIDDEN" if ov else a["verdict"]
    with session_scope() as s:
        row = GateRun(project=project, pr=str(pr or ""), base_ref=base_ref or facts.get("base", ""), head_ref=head_ref or facts.get("head", ""),
                      base_sha=facts.get("base_sha", ""), head_sha=facts["head_sha"], requested_by=user, score=a["score"],
                      impact_penalty=a["impact_penalty"], impact_level=a["impact_level"], verdict=verdict, assessment=a, facts=_trim(facts), summary="")
        s.add(row)
        s.flush()
        rid = row.id
        md = analyzer.render(a, facts, rid, {"user": ov.user, "reason": ov.reason} if ov else None)
        row.summary = md
    audit(user, "release_gate_evaluated", rid, {"verdict": verdict, "score": a["score"], "impact": a["impact_level"], "head": facts["head_sha"][:8]})
    return {"id": rid, "verdict": verdict, "score": a["score"], "impact_level": a["impact_level"], "impact_penalty": a["impact_penalty"],
            "blockers": a["blockers"], "reasons": a["reasons"], "markdown": md, "thresholds": a["thresholds"]}


def _trim(facts: dict) -> dict:
    g = dict(facts.get("graph", {}))
    g["dependents"] = g.get("dependents", [])[:200]
    g["dependent_tests"] = g.get("dependent_tests", [])[:100]
    return {**facts, "graph": g}


def override(run_id: str, user: str, reason: str) -> dict:
    pol = gate_policy()
    if not pol["allow_override"]:
        raise GateError("overrides are switched off by policy")
    reason = (reason or "").strip()
    if len(reason) < pol["override_min_reason_chars"]:
        raise GateError(f"give a written reason of at least {pol['override_min_reason_chars']} characters")
    with session_scope() as s:
        r = s.get(GateRun, run_id)
        if r is None:
            raise GateError("run not found")
        if r.verdict != "BLOCK":
            raise GateError(f"only a blocked run can be overridden (this one is {r.verdict})")
        if pol["override_four_eyes"] and person(r.requested_by) == person(user):
            raise GateError("four-eyes rule: someone other than the person who started this run must override it")
        s.add(GateOverride(run_id=run_id, project=r.project, head_sha=r.head_sha, user=user, reason=reason))
        r.verdict = "OVERRIDDEN"
        r.summary = analyzer.render(r.assessment, r.facts, run_id, {"user": user, "reason": reason})
        head = r.head_sha[:8]
    audit(user, "release_gate_overridden", run_id, {"head": head, "reason": reason[:300]})
    return get(run_id)


def row_dict(r: GateRun, full: bool = False) -> dict:
    d = {"id": r.id, "project": r.project, "pr": r.pr, "head_sha": r.head_sha, "base_sha": r.base_sha, "head_ref": r.head_ref, "base_ref": r.base_ref,
         "requested_by": r.requested_by, "score": r.score, "impact_level": r.impact_level, "impact_penalty": r.impact_penalty,
         "verdict": r.verdict, "created_at": r.created_at.isoformat() + "Z"}
    if full:
        d.update(assessment=r.assessment, facts=r.facts, summary=r.summary)
    return d


def runs(project: str, limit: int = 30) -> list[dict]:
    with session_scope() as s:
        return [row_dict(r) for r in s.scalars(select(GateRun).where(GateRun.project == project).order_by(GateRun.created_at.desc()).limit(limit))]


def get(run_id: str) -> dict:
    with session_scope() as s:
        r = s.get(GateRun, run_id)
        if r is None:
            raise GateError("run not found")
        d = row_dict(r, full=True)
        d["overrides"] = [{"user": o.user, "reason": o.reason, "at": o.created_at.isoformat() + "Z"}
                          for o in s.scalars(select(GateOverride).where(GateOverride.run_id == run_id))]
        return d


def check(project: str, head_sha: str) -> dict:
    """Latest verdict for a commit, for a pipeline that only wants to ask."""
    with session_scope() as s:
        r = s.scalar(select(GateRun).where(GateRun.project == project, GateRun.head_sha.like(head_sha + "%")).order_by(GateRun.created_at.desc()))
        return row_dict(r) if r else {"verdict": "NONE", "head_sha": head_sha}


def collect_local(repo: str, base: str, head: str) -> dict:
    """Run the collector on a repository that lives on this server (sample app by default). The folder must be allowed."""
    from app.onboarding.service import check_path
    root = check_path(repo)
    sys.path.insert(0, str(ROOT_DIR / "scripts"))
    try:
        import qaforge_gate
        return qaforge_gate.collect(str(root), base, head)
    except subprocess.TimeoutExpired as e:
        raise GateError("git took too long") from e
    except RuntimeError as e:
        raise GateError(str(e)) from e
