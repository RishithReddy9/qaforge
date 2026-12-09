"""Guided test drive: put sample Jira tickets and the sample app into the user's own accounts so QAForge can be tried end to end.
Every write is previewed first and happens only after an explicit confirmation. Nothing is deleted or overwritten
without being listed in the preview. Writes bypass no limits of the real systems: they use the saved token's own permissions."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.connections import sample_pack as P
from app.connections.discover import GH_HEADERS, DiscoverError, _req, issue_types
from app.connections.store import effective
from app.core.config import ROOT_DIR, settings
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import WorkflowRun
from app.db.session import session_scope

SKIP_DIRS = {"__pycache__", ".git", "_history", ".pytest_cache", "reports", "test-results", ".playwright-mcp", ".venv", "venv", "node_modules"}


def GH_API() -> str:
    return os.environ.get("GITHUB_API_URL", "https://api.github.com")


class NotReady(Exception):
    """A precondition (connection, confirmation) is not met. The message says what to do."""


def _state_file() -> Path:
    return settings.data_dir / "testdrive.json"


def state() -> dict:
    f = _state_file()
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except Exception:  # noqa: BLE001
        return {}


def _save(d: dict) -> None:
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d, indent=1), encoding="utf-8")


# ----------------------------------------------------------------------------------------------- Jira
def _jira_ctx() -> tuple[str, tuple, str]:
    if effective("ATLASSIAN_MODE") != "cloud":
        raise NotReady("Jira is in demo mode. On the Connections page choose 'Use real Jira' and save your site, email and token first.")
    site, email, tok, key = (effective("ATLASSIAN_SITE_URL"), effective("ATLASSIAN_EMAIL"), effective("ATLASSIAN_API_TOKEN"),
                             effective("JIRA_PROJECT_KEY"))
    if not (site and email and tok and key):
        raise NotReady("Jira site, email, token and project are not all set (Connections page).")
    return site.rstrip("/"), (email, tok), key


def _existing_issues(site: str, auth: tuple, key: str) -> dict[str, str]:
    out, token = {}, None
    while True:
        body: dict = {"jql": f'project = "{key}" AND labels = "{P.LABEL}"', "fields": ["summary"], "maxResults": 100}
        if token:
            body["nextPageToken"] = token
        res = _req("POST", f"{site}/rest/api/2/search/jql", auth=auth, json=body)
        out.update({i["fields"]["summary"]: i["key"] for i in res.get("issues", [])})
        token = res.get("nextPageToken")
        if not token:
            return out


def preview_jira() -> dict:
    site, auth, key = _jira_ctx()
    existing = _existing_issues(site, auth, key)
    items = [{"kind": "Story", "summary": s["summary"], "action": "skip (already there)" if s["summary"] in existing else "create",
              "key": existing.get(s["summary"], ""), "detail": f"{len(s['acceptance_criteria'])} acceptance criteria"
              + (f", {len(s['comments'])} comment(s) incl. a prompt-injection test" if s["comments"] else "")} for s in P.STORIES]
    items += [{"kind": "Bug", "summary": b["summary"], "action": "skip (already there)" if b["summary"] in existing else "create",
               "key": existing.get(b["summary"], ""), "detail": b["priority"] + " priority"} for b in P.BUGS]
    return {"target": f"{site} · project {key}", "label": P.LABEL, "items": items,
            "note": f"Issues are created in project {key} with the label '{P.LABEL}'. Nothing existing is changed or deleted."}


def apply_jira(user: str) -> dict:
    site, auth, key = _jira_ctx()
    types = issue_types({}, key)
    story_t, bug_t = ("Story" if "Story" in types else "Task"), ("Bug" if "Bug" in types else "Task")
    existing = _existing_issues(site, auth, key)

    def create(fields: dict) -> str:
        for _ in range(3):
            try:
                return _req("POST", f"{site}/rest/api/2/issue", auth=auth, json={"fields": fields})["key"]
            except DiscoverError as e:
                if "priority" in str(e) and "priority" in fields:
                    fields.pop("priority")
                    continue
                raise
        raise DiscoverError("could not create the issue")

    created: list[dict] = []
    for b in P.BUGS:
        if b["summary"] in existing:
            created.append({"kind": "Bug", "summary": b["summary"], "key": existing[b["summary"]], "status": "already existed"})
            continue
        labels = [P.LABEL, b["module"]] + (["bug"] if bug_t == "Task" else [])
        k = create({"project": {"key": key}, "summary": b["summary"], "description": b["description"], "issuetype": {"name": bug_t},
                    "labels": labels, "priority": {"name": b["priority"]}})
        created.append({"kind": "Bug", "summary": b["summary"], "key": k, "status": "created"})
    for st in P.STORIES:
        if st["summary"] in existing:
            created.append({"kind": "Story", "summary": st["summary"], "key": existing[st["summary"]], "status": "already existed"})
            continue
        k = create({"project": {"key": key}, "summary": st["summary"], "description": P.story_description(st),
                    "issuetype": {"name": story_t}, "labels": [P.LABEL, st["module"]]})
        for c in st["comments"]:
            _req("POST", f"{site}/rest/api/2/issue/{k}/comment", auth=auth, json={"body": c})
        created.append({"kind": "Story", "summary": st["summary"], "key": k, "status": "created"})
    for c in created:
        c["url"] = f"{site}/browse/{c['key']}"
    d = state()
    d["jira"] = {"project": key, "site": site, "issues": created, "at": utcnow().isoformat() + "Z"}
    _save(d)
    audit(user, "testdrive_jira_created", key, {"created": sum(c["status"] == "created" for c in created)})
    return d["jira"]


# --------------------------------------------------------------------------------------------- GitHub
def _gh_ctx() -> tuple[str, str, str, str]:
    if effective("CI_MODE") != "github":
        raise NotReady("GitHub Actions is not selected. On the Connections page choose 'GitHub Actions' and save your token and repository first.")
    repo, tok = effective("GITHUB_REPO"), effective("GITHUB_ACTIONS_TOKEN")
    if "/" not in repo or not tok:
        raise NotReady("GitHub repository or token is not set (Connections page).")
    return repo, tok, effective("GITHUB_WORKFLOW"), effective("GITHUB_BRANCH")


def _gh(method: str, path: str, tok: str, **kw: Any) -> Any:
    return _req(method, f"{GH_API()}{path}", bearer=tok, headers=GH_HEADERS, **kw)


def sample_files() -> dict[str, bytes]:
    base = ROOT_DIR / "sample-app"
    out = {}
    for p in sorted(base.rglob("*")):
        rel = p.relative_to(base)
        if p.is_file() and not (SKIP_DIRS & set(rel.parts)) and p.suffix not in (".pyc", ".log"):
            out[rel.as_posix()] = p.read_bytes()
    return out


def _remote_tree(repo: str, tok: str, branch: str) -> dict[str, str]:
    try:
        t = _gh("GET", f"/repos/{repo}/git/trees/{branch}", tok, params={"recursive": "1"})
        return {x["path"]: x["sha"] for x in t.get("tree", []) if x["type"] == "blob"}
    except DiscoverError:
        return {}                                   # new, empty repository or unknown branch


def _blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def preview_github() -> dict:
    repo, tok, wf, branch = _gh_ctx()
    info = _gh("GET", f"/repos/{repo}", tok)
    if not (info.get("permissions") or {}).get("push", True):
        raise NotReady("The token cannot write to this repository. Give it Contents: Read and write.")
    branch = info.get("default_branch", branch) or branch
    remote = _remote_tree(repo, tok, branch)
    files = sample_files()
    items = []
    for path, data in files.items():
        same = remote.get(path) == _blob_sha(data)
        items.append({"path": path, "action": "unchanged" if same else ("update" if path in remote else "add"), "bytes": len(data)})
    n = sum(i["action"] != "unchanged" for i in items)
    return {"target": f"{repo} · branch {branch}", "items": items, "workflow": wf,
            "note": (f"{n} file(s) will be added or updated in ONE commit; the workflow then runs by itself (about 2 minutes)."
                     if n else "The repository already has the latest sample code. You can start a CI run again.")}


def apply_github(user: str) -> dict:
    repo, tok, wf, branch = _gh_ctx()
    info = _gh("GET", f"/repos/{repo}", tok)
    branch = info.get("default_branch", branch) or branch
    remote = _remote_tree(repo, tok, branch)
    files = {p: d for p, d in sample_files().items() if remote.get(p) != _blob_sha(d)}
    committed = ""
    if files:
        try:
            try:
                head = _gh("GET", f"/repos/{repo}/git/ref/heads/{branch}", tok)["object"]["sha"]
            except DiscoverError:                                    # empty repository: the Git Data API needs a first commit
                _gh("PUT", f"/repos/{repo}/contents/.qaforge-sample", tok, json={
                    "message": "QAForge: initialise", "content": base64.b64encode(b"QAForge sample repository\n").decode()})
                head = _gh("GET", f"/repos/{repo}/git/ref/heads/{branch}", tok)["object"]["sha"]
            base_tree = _gh("GET", f"/repos/{repo}/git/commits/{head}", tok)["tree"]["sha"]
            entries = []
            for path, data in files.items():
                b = _gh("POST", f"/repos/{repo}/git/blobs", tok, json={"content": base64.b64encode(data).decode(), "encoding": "base64"})
                entries.append({"path": path, "mode": "100644", "type": "blob", "sha": b["sha"]})
            tree = _gh("POST", f"/repos/{repo}/git/trees", tok, json={"base_tree": base_tree, "tree": entries})["sha"]
            commit = _gh("POST", f"/repos/{repo}/git/commits", tok, json={
                "message": "QAForge: add sample app, tests and CI workflow", "tree": tree, "parents": [head]})["sha"]
            _gh("PATCH", f"/repos/{repo}/git/refs/heads/{branch}", tok, json={"sha": commit})
            committed = commit[:7]
        except DiscoverError as e:
            if "workflow" in str(e).lower() or "403" in str(e) or "404" in str(e):
                raise DiscoverError(str(e) + "  If the message mentions workflows: give the token the permission 'Workflows: Read and write' "
                                    "(GitHub > Settings > Developer settings > Fine-grained tokens), then try again.")
            raise
    dispatched = False
    if not committed:
        dispatched = dispatch_ci(user, quiet=True)
    d = state()
    d["github"] = {"repo": repo, "branch": branch, "files_changed": len(files), "commit": committed, "workflow": wf,
                   "dispatched": dispatched, "at": utcnow().isoformat() + "Z"}
    _save(d)
    audit(user, "testdrive_github_pushed", repo, {"files": len(files), "commit": committed})
    return d["github"]


def dispatch_ci(user: str, quiet: bool = False) -> bool:
    """Start the workflow. GitHub needs a few seconds to index a brand-new workflow file, so retry for ~30 s in a thread."""
    repo, tok, wf, branch = _gh_ctx()
    result = {"ok": False}

    def go() -> None:
        for _ in range(7):
            try:
                _gh("POST", f"/repos/{repo}/actions/workflows/{wf}/dispatches", tok, json={"ref": branch}, ok_empty=True)
                result["ok"] = True
                return
            except DiscoverError:
                time.sleep(5)

    th = threading.Thread(target=go, daemon=True)
    th.start()
    th.join(timeout=3)
    audit(user, "testdrive_ci_dispatch", repo, {"workflow": wf})
    return True


# ------------------------------------------------------------------------------------ ingest and status
def run_ingest(user: str) -> dict:
    from app.rag.ingest import ingest_all
    from app.services import ops
    res = ingest_all(settings.default_project)
    ci = ops.sync_ci(settings.default_project)
    d = state()
    d["ingested_at"] = utcnow().isoformat() + "Z"
    _save(d)
    audit(user, "testdrive_ingest", settings.default_project, {})
    return {"ingest": res, "ci": ci}


def checklist() -> dict:
    d = state()
    jira_real, ci_real = effective("ATLASSIAN_MODE") == "cloud", effective("CI_MODE") == "github"
    issues = (d.get("jira") or {}).get("issues", [])
    stories = [i for i in issues if i["kind"] == "Story"]
    keys = [i["key"] for i in issues]
    with session_scope() as s:
        gen = s.scalar(select(WorkflowRun.id).where(WorkflowRun.workflow == "story_to_tests", WorkflowRun.subject.in_(keys or ["-"])).limit(1))
        tri = s.scalar(select(WorkflowRun.id).where(WorkflowRun.workflow == "failure_triage").limit(1)) if ci_real else None
    steps = [
        {"id": "jira", "title": "Connect Jira", "done": jira_real, "where": "/connections",
         "help": "Pick 'Use real Jira', enter site, email and API token, then choose your project."},
        {"id": "github", "title": "Connect GitHub Actions", "done": ci_real and bool(effective("GITHUB_REPO")), "where": "/connections",
         "help": "Enter a token, then choose an empty or throw-away repository."},
        {"id": "tickets", "title": "Create the sample Jira tickets", "done": bool(issues), "needs": "jira",
         "help": "3 stories (one about an AI assistant) and 3 bugs, labelled qaforge-sample."},
        {"id": "code", "title": "Push the sample app to GitHub", "done": bool(d.get("github")), "needs": "github",
         "help": "One commit with the app, its UI tests and the CI workflow. The workflow starts by itself."},
        {"id": "ingest", "title": "Load Jira and CI into QAForge", "done": bool(d.get("ingested_at")),
         "help": "Reads the tickets and the finished CI run (wait about 2 minutes after the push)."},
        {"id": "generate", "title": "Generate test cases for a story", "done": bool(gen),
         "help": "Pick a story, answer the clarifying questions, review and approve."},
        {"id": "triage", "title": "Triage the failing CI tests", "done": bool(tri), "help": "QAForge explains each failure and proposes the next step."},
    ]
    return {"steps": steps, "jira_real": jira_real, "ci_real": ci_real, "stories": stories, "state": d,
            "demo_story": None if stories else "PAY-412"}
