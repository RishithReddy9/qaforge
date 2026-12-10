"""Download CI coverage through the CI connector, store it per run / module / file, and summarise it."""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Optional

from sqlalchemy import select

from app.core.observability import audit
from app.coverage import parse
from app.db.base import utcnow
from app.db.models import CoverageReport, TestRun
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.workspaces import context as wsx

log = logging.getLogger("qaforge.coverage")
CHECK_RUNS = 5                       # only the newest finished runs are asked for a coverage file
_no_file: set[tuple[str, str]] = set()      # runs that published none (not asked again until restart)


def _pct(covered: int, total: int) -> float:
    return round(100 * covered / total, 1) if total else 0.0


def collect(project: str, runs: list[dict]) -> dict:
    """Called by CI sync with the runs the connector listed. Stores a report for each new run that published one."""
    from app.rag.ingest import module_map

    stored, errors = 0, []
    finished = sorted((r for r in runs if r.get("status") in ("passed", "failed")),
                      key=lambda r: r.get("started_at", ""), reverse=True)[:CHECK_RUNS]
    for r in finished:
        with session_scope() as s:
            tr = s.scalar(select(TestRun).where(TestRun.project == project,
                                                TestRun.external_id.in_([r["id"], f"{project}/{r['id']}"])))
            run_id = tr.external_id if tr else r["id"]
            have = s.scalar(select(CoverageReport.id).where(CoverageReport.workspace_key == project,
                                                            CoverageReport.ci_run_id == run_id, CoverageReport.scope == "run"))
        if have or (project, run_id) in _no_file:
            continue
        try:
            res = mcp_gateway.call("api", "ci.get_coverage", {"run_id": r["id"]}, timeout=120)
        except Exception as e:  # noqa: BLE001
            errors.append(f"coverage for {r['id']}: {e}"[:300])
            continue
        if res.get("error"):
            errors.append(f"coverage for {r['id']}: {res['error']}"[:300])
            continue
        if not res.get("content"):
            _no_file.add((project, run_id))
            continue
        try:
            files = parse.parse(res.get("format", ""), res["content"])
        except parse.CoverageError as e:
            log.warning("coverage file of %s ignored: %s", r["id"], e)
            audit("sync", "coverage_rejected", run_id, {"workspace": project, "reason": str(e)[:200]})
            _no_file.add((project, run_id))
            continue
        repo_files = mcp_gateway.call("ingestion", "code.list_files", {}).get("files", []) if wsx.source_dir(project) else []
        store(project, run_id, r.get("commit", ""), res["format"], files, repo_files, module_map(project),
              demo=bool(res.get("demo")), started_at=_when(r.get("started_at", "")))
        stored += 1
    return {"stored": stored, "errors": errors}


def _when(s: str) -> datetime:
    try:
        return datetime.fromisoformat(s.replace("Z", ""))
    except ValueError:
        return utcnow()


def store(project: str, ci_run_id: str, commit: str, fmt: str, files: dict, repo_files: list[str], module_map: dict,
          demo: bool = False, started_at: Optional[datetime] = None) -> None:
    named: dict[str, tuple[int, int]] = {}
    for name, lines in files.items():
        path = parse.match_path(name, repo_files)
        covered, total = sum(lines.values()), len(lines)
        old = named.get(path, (0, 0))
        named[path] = (old[0] + covered, old[1] + total)
    modules: dict[str, tuple[int, int]] = {}
    for path, (covered, total) in named.items():
        for m, cfg in (module_map.get("modules") or {}).items():
            if any(path.startswith(p) for p in cfg.get("paths", [])):
                old = modules.get(m, (0, 0))
                modules[m] = (old[0] + covered, old[1] + total)
    common = {"workspace_key": project, "ci_run_id": ci_run_id, "commit": commit, "format": fmt, "demo": demo,
              "run_started_at": started_at or utcnow()}
    with session_scope() as s:
        s.add(CoverageReport(**common, scope="run", name="", lines_covered=sum(c for c, _ in named.values()),
                             lines_total=sum(t for _, t in named.values())))
        for name, (c, t) in modules.items():
            s.add(CoverageReport(**common, scope="module", name=name, lines_covered=c, lines_total=t))
        for name, (c, t) in named.items():
            s.add(CoverageReport(**common, scope="file", name=name[:400], lines_covered=c, lines_total=t))


def _rows(s, project: str, run_id: str, scope: str) -> list[CoverageReport]:
    return list(s.scalars(select(CoverageReport).where(CoverageReport.workspace_key == project, CoverageReport.ci_run_id == run_id,
                                                       CoverageReport.scope == scope).order_by(CoverageReport.name)))


def for_commit(project: str, head_sha: str) -> Optional[dict]:
    """Measured coverage for exactly this commit, or None. The release gate never borrows another commit's numbers."""
    if not head_sha:
        return None
    with session_scope() as s:
        for run in s.scalars(select(CoverageReport).where(CoverageReport.workspace_key == project, CoverageReport.scope == "run")
                             .order_by(CoverageReport.run_started_at.desc()).limit(100)):
            c = (run.commit or "").strip().lower()
            if re.fullmatch(r"[0-9a-f]{7,64}", c) and (head_sha.lower().startswith(c) or c.startswith(head_sha.lower())):
                return {"run_id": run.ci_run_id, "demo": run.demo,
                        "files": {r.name: (r.lines_covered, r.lines_total) for r in _rows(s, project, run.ci_run_id, "file")}}
    return None


_SOURCE = re.compile(r"\.(py|js|jsx|ts|tsx|java|cs|go|rb|php)$")
_TEST = re.compile(r"(^|/)(tests?|__tests__|spec)/|(^|/)test_|[._](test|spec)\.")


def summary(project: str) -> dict:
    """The latest measured coverage: overall, per module, and changed files that are not fully covered."""
    with session_scope() as s:
        runs = list(s.scalars(select(CoverageReport).where(CoverageReport.workspace_key == project, CoverageReport.scope == "run")
                              .order_by(CoverageReport.run_started_at.desc()).limit(10)))
        if not runs:
            return {"measured": False, "detail": "CI has not published a coverage file yet (coverage.xml or lcov.info)."}
        latest = runs[0]
        modules = [{"name": r.name, "pct": _pct(r.lines_covered, r.lines_total), "covered": r.lines_covered, "total": r.lines_total}
                   for r in _rows(s, project, latest.ci_run_id, "module")]
        files = {r.name: (r.lines_covered, r.lines_total) for r in _rows(s, project, latest.ci_run_id, "file")}
        out = {"measured": True, "run_id": latest.ci_run_id, "commit": latest.commit, "format": latest.format, "demo": latest.demo,
               "at": latest.run_started_at.isoformat() + "Z",
               "overall": {"pct": _pct(latest.lines_covered, latest.lines_total), "covered": latest.lines_covered, "total": latest.lines_total},
               "modules": sorted(modules, key=lambda m: m["pct"]),
               "history": [{"run_id": r.ci_run_id, "pct": _pct(r.lines_covered, r.lines_total)} for r in reversed(runs)]}
    changed: list[str] = []
    if wsx.source_dir(project):
        head = latest.commit if re.fullmatch(r"[0-9a-fA-F]{7,64}", latest.commit or "") else "HEAD"
        try:
            with wsx.use(project):
                changed = mcp_gateway.call("api", "code.get_diff", {"base": f"{head}~1", "head": head}).get("files", [])
        except Exception:  # noqa: BLE001  (the commit may not be in the local clone)
            changed = []
    uncovered = []
    for f in changed:
        if not _SOURCE.search(f) or _TEST.search(f) or f.endswith("__init__.py"):
            continue
        hit = files.get(f)
        if hit is None:
            uncovered.append({"path": f, "pct": None, "missed": None})
        elif hit[0] < hit[1]:
            uncovered.append({"path": f, "pct": _pct(*hit), "missed": hit[1] - hit[0]})
    out["changed_files"] = len(changed)
    out["uncovered_changed"] = sorted(uncovered, key=lambda u: u["pct"] if u["pct"] is not None else -1)
    return out
