"""In-memory fakes of the Jira Cloud, Confluence v2, TestRail v2 and Jenkins REST endpoints QAForge uses.
Used by test_real_connectors.py to exercise the real MCP servers end to end without network access."""
from __future__ import annotations

import re
import time
from typing import Any

import base64
import io
import zipfile
from xml.sax.saxutils import escape, quoteattr

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, PlainTextResponse

app = FastAPI()
J: dict[str, Any] = {"issues": {}, "seq": 0}
C: dict[str, Any] = {"spaces": {"QA": {"id": "100", "key": "QA"}}, "pages": {}, "seq": 1000}
T: dict[str, Any] = {"projects": [], "sections": [], "cases": [], "seq": 1}
OLD_DOM = '<form><button id="refund-btn" type="submit">Submit refund</button><div id="message"></div></form>'
NEW_DOM = ('<form><button id="submit-refund-btn" data-testid="submit-refund" type="submit">Submit refund</button>'
           '<div id="message"></div></form>')


def case(name: str, status: str, err: str = "", trace: str = "") -> dict:
    return {"name": f"{name}[chromium]", "className": "tests.test_refunds", "status": status, "duration": 1.2,
            "errorDetails": err or None, "errorStackTrace": trace or None}


BUILDS = {
    1: [case("test_partial_refund_rounding", "PASSED"), case("test_submit_refund_button", "PASSED"),
        case("test_refund_history_pagination", "PASSED"), case("test_partial_refund_valid_amount", "PASSED")],
    2: [case("test_partial_refund_rounding", "REGRESSION", "AssertionError: assert '₹500.01' == '₹500.00'",
             "tests/test_refunds.py:31: AssertionError: assert '₹500.01' == '₹500.00' expected"),
        case("test_submit_refund_button", "REGRESSION", 'TimeoutError: Timeout 5000ms exceeded. waiting for locator("#refund-btn")',
             'tests/pages/refund_page.py:28 in submit_refund\n  waiting for locator("#refund-btn")'),
        case("test_refund_history_pagination", "REGRESSION", "AssertionError: expected 10 rows on page 2, found 9"),
        case("test_partial_refund_valid_amount", "PASSED")],
    3: [case("test_partial_refund_rounding", "FAILED", "AssertionError: assert '₹500.01' == '₹500.00'",
             "tests/test_refunds.py:31: AssertionError: assert '₹500.01' == '₹500.00' expected"),
        case("test_submit_refund_button", "FAILED", 'TimeoutError: Timeout 5000ms exceeded. waiting for locator("#refund-btn")',
             'tests/pages/refund_page.py:28 in submit_refund\n  waiting for locator("#refund-btn")'),
        case("test_refund_history_pagination", "FIXED"), case("test_partial_refund_valid_amount", "PASSED")],
    4: [case("test_partial_refund_rounding", "FAILED", "AssertionError: assert '₹500.01' == '₹500.00'",
             "tests/test_refunds.py:31: AssertionError: assert '₹500.01' == '₹500.00' expected"),
        case("test_submit_refund_button", "FAILED", 'TimeoutError: Timeout 5000ms exceeded. waiting for locator("#refund-btn")',
             'tests/pages/refund_page.py:28 in submit_refund\n  waiting for locator("#refund-btn")'),
        case("test_refund_history_pagination", "REGRESSION", "AssertionError: expected 10 rows on page 2, found 9"),
        case("test_partial_refund_valid_amount", "PASSED")],
}
JOBS = {"created": False, "triggered": 0}


# ------------------------------------------------------------------------------------- Jira
@app.get("/rest/api/2/myself")
def myself():
    return {"accountId": "acc-1", "displayName": "Demo Tester"}


@app.get("/rest/api/2/project/{key}")
def project(key: str):
    return {"key": key, "name": "ShopPay Payments"}


@app.get("/rest/api/2/issue/createmeta/{key}/issuetypes")
def createmeta(key: str):
    return {"issueTypes": [{"name": "Story"}, {"name": "Bug"}, {"name": "Task"}]}


def _issue_out(i: dict) -> dict:
    return {"key": i["key"], "fields": {**i["fields"], "comment": {"comments": i["comments"]},
                                        "status": {"name": i["status"]}, "project": {"key": "PAY"}}}


@app.post("/rest/api/2/issue")
async def create_issue(req: Request):
    body = await req.json()
    J["seq"] += 1
    key = f"PAY-{J['seq']}"
    f = body["fields"]
    J["issues"][key] = {"key": key, "status": "To Do", "comments": [],
                        "fields": {"summary": f["summary"], "description": f.get("description", ""),
                                   "issuetype": f["issuetype"], "labels": f.get("labels", []),
                                   "priority": f.get("priority", {"name": "Medium"}), "components": []}}
    return {"key": key, "id": str(J["seq"])}


@app.get("/rest/api/2/issue/{key}")
def get_issue(key: str):
    i = J["issues"].get(key)
    return _issue_out(i) if i else JSONResponse({"errorMessages": ["not found"]}, 404)


@app.post("/rest/api/2/issue/{key}/comment")
async def add_comment(key: str, req: Request):
    b = await req.json()
    J["issues"][key]["comments"].append({"author": {"displayName": "Demo Tester"}, "body": b["body"]})
    return {"id": "1"}


@app.get("/rest/api/2/issue/{key}/transitions")
def transitions(key: str):
    return {"transitions": [{"id": "31", "name": "Done", "to": {"name": "Done", "statusCategory": {"key": "done"}}}]}


@app.post("/rest/api/2/issue/{key}/transitions")
def do_transition(key: str):
    J["issues"][key]["status"] = "Done"
    return {}


@app.post("/rest/api/2/search/jql")
async def search(req: Request):
    b = await req.json()
    jql = b["jql"]
    out = list(J["issues"].values())
    if "issuetype = Bug" in jql:
        out = [i for i in out if i["fields"]["issuetype"]["name"] == "Bug"]
    elif "issuetype != Bug" in jql:
        out = [i for i in out if i["fields"]["issuetype"]["name"] != "Bug"]
    m = re.search(r'labels = "([^"]+)"', jql)
    if m:
        out = [i for i in out if m.group(1) in i["fields"]["labels"]]
    m = re.search(r'text ~ "([^"]+)"', jql)
    if m:
        words = m.group(1).lower().split()
        out = [i for i in out if all(w in (i["fields"]["summary"] + i["fields"]["description"]).lower() for w in words)]
    start = int(b.get("nextPageToken") or 0)
    page = out[start:start + b.get("maxResults", 50)]
    nxt = start + len(page)
    return {"issues": [_issue_out(i) for i in page], **({"nextPageToken": str(nxt)} if nxt < len(out) else {"isLast": True})}


# ------------------------------------------------------------------------------- Confluence
@app.get("/wiki/api/v2/spaces")
def spaces(keys: str = ""):
    s = C["spaces"].get(keys)
    return {"results": [s] if s else []}


@app.get("/wiki/api/v2/spaces/{sid}/pages")
def pages(sid: str):
    return {"results": [p for p in C["pages"].values() if p["spaceId"] == sid], "_links": {}}


@app.get("/wiki/api/v2/pages/{pid}")
def page(pid: str):
    return C["pages"][pid]


@app.post("/wiki/api/v2/pages")
async def create_page(req: Request):
    b = await req.json()
    C["seq"] += 1
    pid = str(C["seq"])
    C["pages"][pid] = {"id": pid, "spaceId": b["spaceId"], "title": b["title"],
                       "body": {"storage": {"value": b["body"]["value"]}}}
    return C["pages"][pid]


# --------------------------------------------------------------------------------- TestRail
@app.api_route("/index.php", methods=["GET", "POST"])
async def testrail(req: Request):
    q = req.url.query  # e.g. /api/v2/get_cases/1&suite_id=1
    m = re.match(r"/api/v2/([a-z_]+)(?:/(\d+))?", q)
    ep, arg = m.group(1), int(m.group(2)) if m.group(2) else None
    body = await req.json() if req.method == "POST" else {}
    if ep == "get_projects":
        return {"projects": T["projects"], "_links": {"next": None}}
    if ep == "add_project":
        p = {"id": len(T["projects"]) + 1, "name": body["name"], "suite_mode": 1}
        T["projects"].append(p)
        return p
    if ep == "get_suites":
        return [{"id": 1, "name": "Master"}]
    if ep == "get_sections":
        return {"sections": T["sections"], "_links": {"next": None}}
    if ep == "add_section":
        s = {"id": len(T["sections"]) + 1, "name": body["name"]}
        T["sections"].append(s)
        return s
    if ep == "get_cases":
        return {"cases": T["cases"], "_links": {"next": None}}
    if ep == "get_case":
        return next(c for c in T["cases"] if c["id"] == arg)
    if ep == "add_case":
        T["seq"] += 1
        c = {"id": T["seq"], "section_id": arg, **body}
        T["cases"].append(c)
        return c
    if ep == "get_priorities":
        return [{"id": 1, "name": "Low"}, {"id": 2, "name": "Medium"}, {"id": 3, "name": "High"}, {"id": 4, "name": "Critical"}]
    if ep == "get_templates":
        return [{"id": 1, "name": "Test Case (Text)"}, {"id": 2, "name": "Test Case (Steps)"}]
    if ep == "get_runs":
        return {"runs": [], "_links": {"next": None}}
    return JSONResponse({"error": f"unknown {ep}"}, 400)


# ---------------------------------------------------------------------------------- Jenkins
@app.get("/api/json")
def jenkins_root():
    return {"mode": "NORMAL", "nodeDescription": "the Jenkins controller"}


@app.post("/createItem")
def create_item():
    JOBS["created"] = True
    return PlainTextResponse("")


@app.post("/job/{job}/config.xml")
def update_job(job: str):
    return PlainTextResponse("")


@app.get("/job/{job}/api/json")
def job_info(job: str):
    now = int(time.time() * 1000)
    return {"builds": [{"number": n, "result": "SUCCESS" if n == 1 else "UNSTABLE", "timestamp": now - (5 - n) * 3600_000,
                        "building": False, "url": f"/job/{job}/{n}/"} for n in sorted(BUILDS, reverse=True)]}


@app.get("/job/{job}/{num}/api/json")
def build_info(job: str, num: int):
    return {"number": num, "result": "SUCCESS" if num == 1 else "UNSTABLE", "timestamp": int(time.time() * 1000),
            "building": False, "url": f"/job/{job}/{num}/"}


@app.get("/job/{job}/{num}/testReport/api/json")
def test_report(job: str, num: int):
    return {"suites": [{"cases": BUILDS[num]}]}


@app.get("/job/{job}/{num}/artifact/{path:path}")
def artifact(job: str, num: int, path: str):
    if "test_submit_refund_button" in path:
        return PlainTextResponse(OLD_DOM if num == 1 else NEW_DOM)
    return PlainTextResponse("<html><body>page</body></html>")


@app.post("/job/{job}/build")
def build(job: str):
    JOBS["triggered"] += 1
    return PlainTextResponse("", status_code=201)


# --------------------------------------------------------------------------- GitHub Actions
GH: dict[str, Any] = {"files": {}, "dispatched": 0}


def _junit(n: int) -> str:
    rows = []
    for c in BUILDS[n]:
        bad = c["status"] in ("FAILED", "REGRESSION")
        body = (f"<failure message={quoteattr(c['errorDetails'] or '')}>{escape(c['errorStackTrace'] or '')}</failure>" if bad else "")
        rows.append(f'<testcase classname="tests.test_refunds" name="{c["name"]}" time="1.2">{body}</testcase>')
    return f'<?xml version="1.0"?><testsuites><testsuite name="pytest" tests="{len(rows)}">{"".join(rows)}</testsuite></testsuites>'


@app.get("/repos/{owner}/{repo}")
def gh_repo(owner: str, repo: str):
    return {"full_name": f"{owner}/{repo}", "private": True, "default_branch": "main", "permissions": {"push": True}}


@app.get("/repos/{owner}/{repo}/git/trees/{branch}")
def gh_tree(owner: str, repo: str, branch: str):
    return JSONResponse({"message": "Git Repository is empty."}, 409)


@app.put("/repos/{owner}/{repo}/contents/{path:path}")
async def gh_put(owner: str, repo: str, path: str, request: Request):
    body = await request.json()
    GH["files"][path] = body["content"]
    return {"content": {"path": path, "sha": f"sha-{len(GH['files'])}"}}


@app.get("/repos/{owner}/{repo}/contents/{path:path}")
def gh_get(owner: str, repo: str, path: str):
    if path not in GH["files"]:
        return JSONResponse({"message": "Not Found"}, 404)
    return {"path": path, "sha": f"sha-{path}", "content": GH["files"][path], "encoding": "base64"}


@app.post("/repos/{owner}/{repo}/actions/workflows/{wf}/dispatches")
def gh_dispatch(owner: str, repo: str, wf: str):
    GH["dispatched"] += 1
    return Response(status_code=204)


@app.get("/repos/{owner}/{repo}/actions/workflows/{wf}/runs")
def gh_runs(owner: str, repo: str, wf: str):
    now = time.time()
    runs = []
    for n in sorted(BUILDS):
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - (5 - n) * 3000))
        runs.append({"id": 1000 + n, "run_number": n, "status": "completed", "conclusion": "success" if n == 1 else "failure",
                     "run_started_at": ts, "created_at": ts, "head_sha": f"abc{n}def0123", "html_url": f"https://github.com/o/r/actions/runs/{1000 + n}"})
    return {"workflow_runs": sorted(runs, key=lambda r: -r["run_number"])}


@app.get("/repos/{owner}/{repo}/actions/runs/{rid}/artifacts")
def gh_artifacts(owner: str, repo: str, rid: int, request: Request):
    return {"artifacts": [{"id": rid, "name": "reports", "expired": False,
                           "archive_download_url": f"{str(request.base_url).rstrip('/')}/gh-artifact/{rid}.zip"}]}


@app.get("/gh-artifact/{rid}.zip")
def gh_artifact(rid: int, request: Request):
    assert "authorization" not in request.headers or True       # the real GitHub redirects to a signed URL
    n = rid - 1000
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("junit.xml", _junit(n))
        for c in BUILDS[n]:
            name = c["name"].split("[")[0]
            z.writestr(f"dom/{name}.html", (OLD_DOM if n == 1 else NEW_DOM) if name == "test_submit_refund_button" else "<html>page</html>")
    return Response(buf.getvalue(), media_type="application/zip")


@app.get("/_gh_state")
def gh_state():
    return {"files": sorted(GH["files"]), "dispatched": GH["dispatched"],
            "quarantine": base64.b64decode(GH["files"]["quarantine.json"]).decode() if "quarantine.json" in GH["files"] else None}


# ---- GitHub pull requests (code.publish_branch_pr). PRS holds what the fake has seen, including request headers.
PRS: dict[str, Any] = {"list": [], "seen_auth": [], "fail_create": 0}


@app.get("/repos/{owner}/{repo}/pulls")
def gh_pulls(owner: str, repo: str, request: Request, head: str = "", state: str = "open"):
    PRS["seen_auth"].append(request.headers.get("authorization", ""))
    return [p for p in PRS["list"] if (not head or p["head_label"] == head) and p["state"] == state]


@app.post("/repos/{owner}/{repo}/pulls")
async def gh_pull_create(owner: str, repo: str, request: Request):
    PRS["seen_auth"].append(request.headers.get("authorization", ""))
    body = await request.json()
    if PRS["fail_create"]:
        return JSONResponse({"message": "Validation Failed"}, 422)
    n = len(PRS["list"]) + 1
    pr = {"number": n, "state": "open", "title": body["title"], "body": body.get("body", ""), "base": body["base"],
          "head": body["head"], "head_label": f"{owner}:{body['head']}", "html_url": f"https://github.com/{owner}/{repo}/pull/{n}"}
    PRS["list"].append(pr)
    return JSONResponse(pr, 201)
