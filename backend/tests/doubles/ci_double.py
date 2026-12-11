"""CI stand-in for the tests and evals: runs, logs, evidence, rerun, quarantine and coverage."""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "mcp-servers"))
from _common import workspace_tools, ws  # noqa: E402
from _state import SEED_DIR, load_state, save_state  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("ci-mock")
workspace_tools(app)
NAME = "ci"
COVERAGE_RUN = "RUN-5521"          # the demo run that "published" a coverage file


def _runs(s: dict) -> dict:
    """The demo runs belong to the PAY workspace."""
    c = ws()
    return {k: r for k, r in s["runs"].items() if c is None or r.get("project", "PAY") == c.get("jira_project")}


@app.tool()
def ci_list_runs(pipeline: str = "") -> dict:
    """List CI runs with pass/fail counts."""
    runs = _runs(load_state(NAME)).values()
    out = []
    for r in runs:
        if pipeline and r["pipeline"] != pipeline:
            continue
        failed = [t["test"] for t in r["results"] if t["status"] == "failed"]
        out.append({"id": r["id"], "pipeline": r["pipeline"], "status": r["status"], "commit": r["commit"],
                    "started_at": r["started_at"], "total": len(r["results"]), "failed": failed})
    return {"runs": sorted(out, key=lambda x: x["started_at"], reverse=True)}


@app.tool()
def ci_get_run(run_id: str) -> dict:
    """Get a run with every test result."""
    r = _runs(load_state(NAME)).get(run_id)
    if not r:
        return {"error": "not found"}
    return {**r, "results": [{k: v for k, v in t.items() if k not in ("dom_before", "dom_after")} for t in r["results"]]}


@app.tool()
def ci_get_test_evidence(run_id: str, test: str) -> dict:
    """Logs, error, retry history and DOM snapshots (before/after) for one failed test."""
    r = _runs(load_state(NAME)).get(run_id)
    if not r:
        return {"error": "run not found"}
    for t in r["results"]:
        if t["test"] == test:
            return t
    return {"error": "test not found"}


@app.tool()
def ci_get_test_history(test: str, limit: int = 10) -> dict:
    """Pass/fail history of a test across runs (newest last)."""
    s = load_state(NAME)
    hist = []
    for r in sorted(_runs(s).values(), key=lambda x: x["started_at"]):
        for t in r["results"]:
            if t["test"] == test:
                hist = t.get("history") or hist + [t["status"]]
    return {"test": test, "history": hist[-limit:]}


@app.tool()
def ci_rerun_job(run_id: str, reason: str = "", tests: list[str] | None = None) -> dict:
    """Request a re-run (reversible, low risk)."""
    s = load_state(NAME)
    s.setdefault("reruns", []).append({"run_id": run_id, "reason": reason, "tests": tests or [],
                                       "at": datetime.now().isoformat(timespec="seconds")})
    save_state(NAME, s)
    return {"ok": True, "queued": run_id, "detail": f"Re-running only {', '.join(tests)}." if tests else "Every test is running."}


@app.tool()
def ci_quarantine_test(test: str, reason: str = "") -> dict:
    """Quarantine a flaky test so it no longer blocks the pipeline (reversible)."""
    s = load_state(NAME)
    if test not in s.setdefault("quarantined", []):
        s["quarantined"].append(test)
    save_state(NAME, s)
    return {"ok": True, "quarantined": s["quarantined"]}


@app.tool()
def ci_get_coverage(run_id: str) -> dict:
    """The coverage file a run published (Cobertura or lcov). Empty content = the run published none."""
    if run_id != COVERAGE_RUN or run_id not in _runs(load_state(NAME)):
        return {"format": "", "content": ""}
    return {"format": "cobertura", "content": (SEED_DIR / "coverage_demo.xml").read_text(encoding="utf-8"), "demo": True}


@app.tool()
def ci_get_commit_results(sha: str) -> dict:
    """The stand-in has no pull request runs."""
    return {"results": None}


if __name__ == "__main__":
    app.run()
