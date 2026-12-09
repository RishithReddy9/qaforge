"""Real cloud CI MCP server: GitHub Actions (REST API + the 'reports' artifact of each run).

Same tool names and shapes as ci_mock.py / jenkins_ci.py. Run ids look like 'ui-tests#14' (workflow name + run number).
Nothing has to be installed or reachable from the internet: the pipeline runs on GitHub's machines and QAForge *polls*
this API. Evidence per failed test comes from the artifact the workflow uploads: junit.xml + reports/dom/<test>.html
(a DOM snapshot of every test) for this run and the last passing run.

Quarantine: the quarantine list is committed to the repo as quarantine.json (the cloud runner cannot see local files).

Env: GITHUB_REPO (owner/name), GITHUB_ACTIONS_TOKEN (fine-grained PAT: Actions + Contents read/write),
     GITHUB_WORKFLOW (ui-tests.yml), GITHUB_BRANCH (main), GITHUB_API_URL (https://api.github.com; GitHub Enterprise ok)
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import STATE_DIR  # noqa: E402
from _http import Api, ApiError, safe_tools  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("github-actions")
safe_tools(app)
REPO = os.getenv("GITHUB_REPO", "")
WORKFLOW = os.getenv("GITHUB_WORKFLOW", "ui-tests.yml")
BRANCH = os.getenv("GITHUB_BRANCH", "main")
PIPELINE = WORKFLOW.rsplit(".", 1)[0]
CACHE = STATE_DIR / "gha_cache"
GH_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
_api: Api | None = None


def api() -> Api:
    global _api
    if _api is None:
        if not REPO or "/" not in REPO:
            raise ApiError("GITHUB_REPO must look like owner/name (check .env)")
        _api = Api(os.getenv("GITHUB_API_URL", "https://api.github.com"), bearer=os.getenv("GITHUB_ACTIONS_TOKEN", ""))
    return _api


def gh(path: str, **kw):
    return api().request(kw.pop("method", "GET"), f"/repos/{REPO}{path}", headers={**GH_HEADERS, **kw.pop("headers", {})}, **kw)


def _test_name(name: str) -> str:
    return re.sub(r"\[.*\]$", "", name)  # drop pytest-playwright's [chromium] suffix


def _status(run: dict) -> str:
    if run.get("status") != "completed":
        return "running"
    return {"success": "passed", "failure": "failed", "timed_out": "failed", "cancelled": "cancelled"}.get(
        run.get("conclusion") or "", (run.get("conclusion") or "unknown"))


def _started(run: dict) -> str:
    return (run.get("run_started_at") or run.get("created_at") or "").replace("Z", "")


_runs_cache: dict = {"at": 0.0, "limit": 0, "runs": []}


def runs(limit: int = 10) -> list[dict]:
    """Recent runs, cached for 15 s: one triage touches this list many times and GitHub rate-limits the API."""
    c = _runs_cache
    if time.time() - c["at"] < 15 and c["limit"] >= limit:
        return c["runs"][:limit]
    res = gh(f"/actions/workflows/{WORKFLOW}/runs", params={"per_page": max(limit, 30), "branch": BRANCH})
    c.update(at=time.time(), limit=max(limit, 30), runs=res.get("workflow_runs", []))
    return c["runs"][:limit]


def _find(run_id: str) -> dict | None:
    num = int(run_id.rpartition("#")[2])
    for r in runs(30):
        if r["run_number"] == num:
            return r
    return None


# ------------------------------------------------------------------ artifact (junit + DOM snapshots), cached
def _parse_junit(xml_text: str) -> list[dict]:
    out = []
    for tc in ET.fromstring(xml_text).iter("testcase"):
        fail = tc.find("failure") if tc.find("failure") is not None else tc.find("error")
        status = "failed" if fail is not None else "skipped" if tc.find("skipped") is not None else "passed"
        text = (fail.text or "") if fail is not None else ""
        out.append({"test": _test_name(tc.get("name", "")), "status": status, "duration_ms": int(float(tc.get("time") or 0) * 1000),
                    "error": ((fail.get("message") if fail is not None else "") or text)[:1000], "trace": text[-2500:]})
    return out


def _results(run: dict) -> list[dict]:
    """Test results of a finished run (downloaded once, then cached on disk). Empty when no artifact exists."""
    if run.get("status") != "completed":
        return []
    d = CACHE / str(run["id"])
    done = d / "results.json"
    if done.exists():
        return json.loads(done.read_text(encoding="utf-8"))
    results: list[dict] = []
    try:
        arts = gh(f"/actions/runs/{run['id']}/artifacts").get("artifacts", [])
        art = next((a for a in arts if a["name"] == "reports" and not a.get("expired")), None)
        if art:
            z = zipfile.ZipFile(io.BytesIO(api().request("GET", art["archive_download_url"], headers=GH_HEADERS, raw=True).content))
            d.mkdir(parents=True, exist_ok=True)
            for name in z.namelist():
                if name.endswith("junit.xml"):
                    results = _parse_junit(z.read(name).decode("utf-8", "replace"))
                elif "/dom/" in "/" + name and name.endswith(".html"):
                    (d / "dom").mkdir(exist_ok=True)
                    (d / "dom" / Path(name).name).write_bytes(z.read(name))
    except (ApiError, zipfile.BadZipFile, ET.ParseError):
        return []        # not cached: try again next time (token scope, network, artifact still uploading)
    d.mkdir(parents=True, exist_ok=True)
    done.write_text(json.dumps(results), encoding="utf-8")
    return results


def _dom(run: dict, test: str) -> str | None:
    p = CACHE / str(run["id"]) / "dom" / f"{test}.html"
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else None


# ------------------------------------------------------------------------------------------------- tools
@app.tool()
def ci_list_runs(pipeline: str = "") -> dict:
    """List recent workflow runs with pass/fail counts."""
    try:
        out = []
        for r in runs(8):
            res = _results(r)
            item = {"id": f"{PIPELINE}#{r['run_number']}", "pipeline": PIPELINE, "status": _status(r),
                    "commit": (r.get("head_sha") or "")[:7], "started_at": _started(r), "total": len(res),
                    "failed": [t["test"] for t in res if t["status"] == "failed"], "url": r.get("html_url")}
            if r.get("status") == "completed" and r.get("conclusion") == "failure" and not res:
                item["note"] = "the pipeline failed before test results were produced — open the run on GitHub"
            out.append(item)
        return {"runs": out}
    except ApiError as e:
        hint = (" — the workflow is not in the repo yet: run `python scripts/dev.py seed-real github`"
                if "/actions/workflows/" in str(e) and "404" in str(e) else "")
        return {"error": str(e) + hint, "runs": []}


@app.tool()
def ci_get_run(run_id: str) -> dict:
    """Get a run with every test result."""
    try:
        r = _find(run_id)
        if r is None:
            return {"error": f"{run_id} not found (only the latest 30 runs are searched)"}
        return {"id": run_id, "pipeline": PIPELINE, "status": _status(r), "commit": (r.get("head_sha") or "")[:7],
                "started_at": _started(r), "url": r.get("html_url"),
                "results": [{k: t[k] for k in ("test", "status", "duration_ms", "error")} for t in _results(r)]}
    except ApiError as e:
        return {"error": str(e)}


def _history(test: str, upto: int, limit: int = 6) -> list[str]:
    hist = []
    for r in sorted(runs(20), key=lambda x: x["run_number"]):
        if r["run_number"] > upto:
            continue
        t = next((t for t in _results(r) if t["test"] == test), None)
        if t:
            hist.append(t["status"])
    return hist[-limit:]


@app.tool()
def ci_get_test_evidence(run_id: str, test: str) -> dict:
    """Error, stack trace, history and DOM snapshots (this run + last passing run) for one test."""
    try:
        r = _find(run_id)
        if r is None:
            return {"error": f"{run_id} not found"}
        t = next((t for t in _results(r) if t["test"] == test), None)
        if t is None:
            return {"error": f"{test} not found in {run_id} (artifact missing or expired — GitHub keeps it 7 days here)"}
        dom_before = None
        for prev in sorted(runs(20), key=lambda x: -x["run_number"]):
            if prev["run_number"] >= r["run_number"]:
                continue
            pt = next((x for x in _results(prev) if x["test"] == test), None)
            if pt and pt["status"] == "passed":
                dom_before = _dom(prev, test)
                break
        return {"test": test, "status": t["status"], "error": t["error"], "log_tail": t["trace"],
                "history": _history(test, r["run_number"]), "retries": 1, "dom_before": dom_before,
                "dom_after": _dom(r, test), "screenshot": r.get("html_url")}
    except ApiError as e:
        return {"error": str(e)}


@app.tool()
def ci_get_test_history(test: str, limit: int = 10) -> dict:
    """Pass/fail history of a test across runs (oldest first)."""
    try:
        latest = max((r["run_number"] for r in runs(20)), default=0)
        return {"test": test, "history": _history(test, latest, limit)}
    except ApiError as e:
        return {"error": str(e), "history": []}


@app.tool()
def ci_rerun_job(run_id: str, reason: str = "") -> dict:
    """Start a new run of the workflow on the main branch (reversible, autonomy L3)."""
    try:
        gh(f"/actions/workflows/{WORKFLOW}/dispatches", method="POST", json={"ref": BRANCH}, raw=True)
        _runs_cache["at"] = 0.0
        return {"ok": True, "queued": PIPELINE, "reason": reason}
    except ApiError as e:
        return {"error": str(e)}


@app.tool()
def ci_quarantine_test(test: str, reason: str = "") -> dict:
    """Quarantine a flaky test: commits it to quarantine.json in the repo; the sample app's conftest skips listed tests,
    so the next run no longer fails because of it. Reversible: delete the entry (or the file) in GitHub."""
    try:
        path, sha, items = "quarantine.json", None, {}
        try:
            cur = gh(f"/contents/{path}", params={"ref": BRANCH})
            sha, items = cur["sha"], json.loads(base64.b64decode(cur["content"]).decode("utf-8") or "{}")
        except ApiError as e:
            if "404" not in str(e):
                raise
        items[test] = {"reason": reason[:200], "since": datetime.now().isoformat(timespec="seconds")}
        body = {"message": f"QAForge: quarantine flaky test {test}", "branch": BRANCH,
                "content": base64.b64encode(json.dumps(items, indent=2).encode()).decode()}
        if sha:
            body["sha"] = sha
        gh(f"/contents/{path}", method="PUT", json=body, raw=True)
        return {"ok": True, "quarantined": sorted(items)}
    except ApiError as e:
        return {"error": str(e)}


if __name__ == "__main__":
    app.run()
