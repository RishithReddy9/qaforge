"""Test evidence: collect what QAForge knows about a change, assess it and keep the result. It warns; it never blocks."""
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
from app.db.models import Defect, GateRun, KnowledgeChunk, QuarantinedTest, TestResult, TestRun
from app.db.session import session_scope
from app.gate import analyzer
from app.governance.policy import policy as gov_policy
from app.workspaces import context as wsx


class GateError(Exception):
    pass


def gate_policy(project: str = "") -> dict:
    """The thresholds from policy.yaml, plus the critical modules the workspace has named."""
    return {**analyzer.DEFAULTS, **(gov_policy().get("release_gate") or {}),
            "critical_modules": wsx.mapping(project)["critical_modules"] if project else []}


def _module_map(project: str) -> dict:
    if os.getenv("GATE_MODULE_MAP"):
        p = Path(os.environ["GATE_MODULE_MAP"])
        return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else {}
    from app.rag.ingest import module_map
    return module_map(project)


def _context(project: str, head_sha: str) -> dict:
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
        open_p1 = [d.external_id for d in s.scalars(select(Defect).where(Defect.project == project, Defect.severity == "P1",
                                                                         Defect.status == "filed")) if d.external_id]
    from app.coverage import service as coverage
    from app.testing import library
    return {"cases": library.cases(project), "coverage": coverage.for_commit(project, head_sha), "module_map": mm, "ci": ci,
            "quarantined": quarantined, "bug_modules": bug_modules, "open_p1": open_p1}


def evaluate(project: str, facts: dict, user: str, pr: str = "", base_ref: str = "", head_ref: str = "", title: str = "",
             ci: Optional[dict] = None) -> dict:
    """`ci` is the test results of this commit when the caller has them (a pull request's run is not in the main branch's)."""
    if not isinstance(facts, dict) or "files" not in facts or "head_sha" not in facts:
        raise GateError("these are not the facts of a change (missing files or head_sha)")
    ctx = _context(project, facts["head_sha"])
    if ci:
        ctx["ci"] = ci
    ctx["names"] = [*facts.get("messages", []), head_ref or facts.get("head", ""), title]
    a = analyzer.assess(facts, gate_policy(project), ctx)
    with session_scope() as s:
        # score, impact_penalty and impact_level are columns of the old gate; they are no longer used
        row = GateRun(project=project, pr=str(pr or ""), base_ref=base_ref or facts.get("base", ""), head_ref=head_ref or facts.get("head", ""),
                      base_sha=facts.get("base_sha", ""), head_sha=facts["head_sha"], requested_by=user, score=0,
                      impact_penalty=0, impact_level="", verdict=a["verdict"], assessment=a, facts=_trim(facts), summary="")
        s.add(row)
        s.flush()
        rid = row.id
        md = analyzer.render(a, facts, rid)
        row.summary = md
    audit(user, "test_evidence_checked", rid, {"result": analyzer.headline(a), "head": facts["head_sha"][:8]})
    return {"id": rid, "verdict": a["verdict"], "headline": analyzer.headline(a), "evidence": a["evidence"], "risks": a["risks"], "markdown": md}


def _trim(facts: dict) -> dict:
    g = dict(facts.get("graph", {}))
    g["dependents"] = g.get("dependents", [])[:200]
    g["dependent_tests"] = g.get("dependent_tests", [])[:100]
    return {**facts, "graph": g}


def row_dict(r: GateRun, full: bool = False) -> dict:
    new = "evidence" in (r.assessment or {})
    d = {"id": r.id, "project": r.project, "pr": r.pr, "head_sha": r.head_sha, "base_sha": r.base_sha, "head_ref": r.head_ref, "base_ref": r.base_ref,
         "requested_by": r.requested_by, "verdict": r.verdict, "headline": analyzer.headline(r.assessment) if new else "older check",
         "created_at": r.created_at.isoformat() + "Z"}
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
            raise GateError("check not found")
        return row_dict(r, full=True)


def collect(project: str, base: str, commit: str) -> dict:
    """The facts of one commit of a workspace's repository, compared with its base branch."""
    root = wsx.source_dir(project)
    if not root:
        raise GateError("this workspace has no source folder yet")
    exists = lambda ref: subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd=root,  # noqa: E731
                                        capture_output=True).returncode == 0
    if base.startswith("-") or not exists(commit):
        raise GateError(f"commit {commit[:8]} is not in the copy of the repository")
    ref = next((r for r in (f"origin/{base}", base) if exists(r)), "")
    if not ref:
        raise GateError(f"base branch {base} was not found")
    return _facts(str(root), ref, commit)


def _facts(root: str, base: str, head: str) -> dict:
    sys.path.insert(0, str(ROOT_DIR / "scripts"))
    try:
        import qaforge_gate
        return qaforge_gate.collect(root, base, head)
    except subprocess.TimeoutExpired as e:
        raise GateError("git took too long") from e
    except RuntimeError as e:
        raise GateError(str(e)) from e


def collect_local(repo: str, base: str, head: str) -> dict:
    """Run the collector on a repository that lives on this server (a workspace's source folder). The folder must be allowed."""
    from app.onboarding.service import check_path
    return _facts(str(check_path(repo)), base, head)
