"""Read-only calls that list what the saved (or just-typed) credentials can see, so people pick from lists instead of typing keys."""
from __future__ import annotations

import base64
import io
import os
import zipfile
from typing import Any, Optional

import httpx
import yaml

from app.core import netguard as _netguard
from app.connections.store import effective
from app.llm.providers import _tls_for

GH_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}


class DiscoverError(Exception):
    pass


def _val(values: dict, key: str) -> str:
    v = (values or {}).get(key)
    return str(v).strip() if v not in (None, "", "__clear__") else effective(key)


def _explain(e: Exception) -> str:
    m = str(e)
    if "CERTIFICATE_VERIFY_FAILED" in m or "unable to get local issuer" in m:
        return ("TLS certificate not trusted (typical behind a company proxy). Run `pip install truststore`, or set "
                "REAL_TOOLS_CA_BUNDLE to your company CA file.")
    if isinstance(e, (httpx.ConnectTimeout, httpx.ReadTimeout)):
        return "timed out: a firewall or proxy may be blocking it (set HTTPS_PROXY if your company needs one)"
    if isinstance(e, httpx.ConnectError):
        return f"cannot connect: {m[:150]} (wrong URL, no internet, or blocked by the company network)"
    return f"{type(e).__name__}: {m[:200]}"


def _req(method: str, url: str, *, auth: Optional[tuple] = None, bearer: str = "", params: Optional[dict] = None,
         headers: Optional[dict] = None, json: Any = None, ok_empty: bool = False) -> Any:
    host = httpx.URL(url).host
    try:
        _netguard.guard_host(host)
    except _netguard.BlockedHost as e:
        raise DiscoverError(str(e))
    h = {"Accept": "application/json", **(headers or {})}
    if bearer:
        h["Authorization"] = f"Bearer {bearer}"
    try:
        with httpx.Client(verify=_tls_for(os.getenv("REAL_TOOLS_CA_BUNDLE", "")), timeout=30, follow_redirects=True) as c:
            r = c.request(method, url, auth=auth, headers=h, params=params, json=json)
    except Exception as e:  # noqa: BLE001
        raise DiscoverError(_explain(e))
    if r.status_code >= 400:
        hint = {401: "sign-in failed: check the email/user and the API token or key", 403: "this account or token is not allowed to do that",
                404: "not found: check the URL, project key or repository name"}.get(r.status_code, "")
        raise DiscoverError(f"HTTP {r.status_code} {hint}. {r.text[:200]}".strip())
    if not r.content:
        return {}
    try:
        return r.json()
    except ValueError:
        if ok_empty:
            return {}
        raise DiscoverError("the server did not return JSON: is the URL the site address (for example https://yourteam.atlassian.net)?")


def _get(url: str, **kw: Any) -> Any:
    return _req("GET", url, **kw)


def _jira(values: dict) -> tuple[str, tuple]:
    site, email, tok = _val(values, "ATLASSIAN_SITE_URL").rstrip("/"), _val(values, "ATLASSIAN_EMAIL"), _val(values, "ATLASSIAN_API_TOKEN")
    if not (site and email and tok):
        raise DiscoverError("enter the site URL, email and API token first")
    return site, (email, tok)


def jira_projects(values: dict) -> list[dict]:
    site, auth = _jira(values)
    out, start = [], 0
    while start < 500:
        d = _get(f"{site}/rest/api/3/project/search", auth=auth, params={"maxResults": 50, "startAt": start, "orderBy": "name"})
        out += [{"key": p["key"], "name": p["name"], "type": p.get("projectTypeKey", "")} for p in d.get("values", [])]
        if d.get("isLast", True) or not d.get("values"):
            break
        start += 50
    return out


def confluence_spaces(values: dict) -> list[dict]:
    site, auth = _jira(values)
    out, url, params = [], f"{site}/wiki/api/v2/spaces", {"limit": 100}
    for _ in range(5):
        d = _get(url, auth=auth, params=params)
        out += [{"key": s["key"], "name": s["name"], "type": s.get("type", "")} for s in d.get("results", [])
                if s.get("status", "current") == "current"]
        nxt = (d.get("_links") or {}).get("next")
        if not nxt:
            break
        url, params = (site + "/wiki" + nxt if nxt.startswith("/api") else site + nxt), None
    return out


def issue_types(values: dict, project: str) -> list[str]:
    site, auth = _jira(values)
    d = _get(f"{site}/rest/api/2/issue/createmeta/{project}/issuetypes", auth=auth)
    return [t["name"] for t in (d.get("issueTypes") or d.get("values") or [])]


def github_repos(values: dict) -> list[dict]:
    tok = _val(values, "GITHUB_ACTIONS_TOKEN")
    if not tok:
        raise DiscoverError("enter the GitHub token first")
    api = os.getenv("GITHUB_API_URL", "https://api.github.com")
    d = _get(f"{api}/user/repos", bearer=tok, headers=GH_HEADERS,
             params={"per_page": 100, "sort": "pushed", "affiliation": "owner,collaborator,organization_member"})
    return [{"key": r["full_name"], "name": r["full_name"], "private": r["private"], "default_branch": r.get("default_branch", "main"),
             "can_push": bool((r.get("permissions") or {}).get("push", True))} for r in d]


def github_workflows(values: dict, repo: str) -> list[dict]:
    tok = _val(values, "GITHUB_ACTIONS_TOKEN")
    api = os.getenv("GITHUB_API_URL", "https://api.github.com")
    d = _get(f"{api}/repos/{repo}/actions/workflows", bearer=tok, headers=GH_HEADERS)
    return [{"key": w["path"].split("/")[-1], "name": f"{w['name']} ({w['path']})", "state": w.get("state", "")} for w in d.get("workflows", [])]


def github_branches(values: dict, repo: str) -> list[dict]:
    tok = _val(values, "GITHUB_ACTIONS_TOKEN")
    api = os.getenv("GITHUB_API_URL", "https://api.github.com")
    d = _get(f"{api}/repos/{repo}/branches", bearer=tok, headers=GH_HEADERS, params={"per_page": 100})
    return [{"key": b["name"], "name": b["name"]} for b in d]


MAX_ARTIFACT_BYTES = 50_000_000


def _download(url: str, bearer: str) -> bytes:
    """An artifact zip. GitHub redirects to a signed address; httpx drops the token when the host changes."""
    try:
        _netguard.guard_host(httpx.URL(url).host)
        with httpx.Client(verify=_tls_for(os.getenv("REAL_TOOLS_CA_BUNDLE", "")), timeout=60, follow_redirects=True) as c:
            r = c.get(url, headers={**GH_HEADERS, "Authorization": f"Bearer {bearer}"})
    except Exception as e:  # noqa: BLE001
        raise DiscoverError(_explain(e))
    if r.status_code >= 400:
        raise DiscoverError(f"HTTP {r.status_code} while downloading the artifact")
    if len(r.content) > MAX_ARTIFACT_BYTES:
        raise DiscoverError("the artifact is larger than 50 MB")
    return r.content


def check_repo(repo: str, workflow: str = "", branch: str = "") -> list[dict]:
    """What QAForge needs from a repository, one line each: {title, ok, detail}. Reads only; starts nothing."""
    workflow, branch = workflow or "ui-tests.yml", branch or "main"
    token = _val({}, "GITHUB_ACTIONS_TOKEN")
    api = os.getenv("GITHUB_API_URL", "https://api.github.com")
    out: list[dict] = []

    def add(title: str, ok: bool, detail: str) -> None:
        out.append({"title": title, "ok": bool(ok), "detail": detail})

    def get(path: str, **kw: Any) -> Any:
        return _get(f"{api}/repos/{repo}{path}", bearer=token, headers=GH_HEADERS, **kw)

    if not token:
        add("GitHub is connected", False, "Add a GitHub token in step 1.")
        return out
    if not repo:
        add("A repository is chosen", False, "Choose the repository on this workspace.")
        return out
    try:
        info = get("")
    except DiscoverError as e:
        add("The token can see the repository", False, f"{repo}: {e}")
        return out
    add("The token can see the repository", True, repo)
    push = bool((info.get("permissions") or {}).get("push"))
    add("Contents: read and write", push, "ok" if push else "Give the token Contents: Read and write (QAForge pushes fix branches).")
    for title, path, need in (("Pull requests: read", "/pulls", "Pull requests: Read and write"),
                              ("Actions: read", "/actions/workflows", "Actions: Read and write")):
        try:
            get(path, params={"per_page": 1})
            add(title, True, "ok")
        except DiscoverError as e:
            add(title, False, f"Give the token {need}. ({e})")

    where = f".github/workflows/{workflow} on branch {branch}"
    try:
        text = base64.b64decode(get(f"/contents/.github/workflows/{workflow}", params={"ref": branch})["content"]).decode("utf-8", "replace")
        doc = yaml.safe_load(text) or {}
        on = doc.get("on", doc.get(True))                               # YAML reads a bare `on:` as the boolean true
        can_start = "workflow_dispatch" in (on if isinstance(on, (dict, list)) else [on])
        add("QAForge can start the workflow", can_start,
            "It has a workflow_dispatch trigger. Starting it also needs Actions: Read and write, which GitHub only shows when a run is started."
            if can_start else f"Add `workflow_dispatch:` under `on:` in {where}.")
    except (DiscoverError, KeyError, ValueError, AttributeError, yaml.YAMLError) as e:
        add("QAForge can start the workflow", False,
            f"There is no file {where}. Check the workflow file and branch on this workspace." if str(e).startswith("HTTP 404")
            else f"Could not read {where}: {str(e)[:160]}")

    reads = "Your tests read the quarantine list"
    try:
        tree = get(f"/git/trees/{branch}", params={"recursive": "1"}).get("tree", [])
        conftests = [t["path"] for t in tree if t.get("type") == "blob" and t["path"].split("/")[-1] == "conftest.py"][:10]
        found = next((c for c in conftests if "quarantine.json" in base64.b64decode(
            get(f"/contents/{c}", params={"ref": branch})["content"]).decode("utf-8", "replace")), "")
        add(reads, bool(found), f"{found} reads quarantine.json." if found else
            "No conftest.py mentions quarantine.json, so quarantining a test would not skip it. "
            "sample-app/tests/conftest.py shows how.")
    except (DiscoverError, KeyError, ValueError) as e:
        add(reads, False, f"Could not check: {str(e)[:160]}")

    results = "A run uploads the test results"
    try:
        runs = get(f"/actions/workflows/{workflow}/runs", params={"status": "completed", "branch": branch, "per_page": 5}).get("workflow_runs", [])
        if not runs:
            add(results, False, f"{workflow} has no finished run on {branch} yet. Start one in GitHub's Actions tab, then check again.")
            return out
        latest = runs[0]
        artifacts = get(f"/actions/runs/{latest['id']}/artifacts").get("artifacts", [])
        reports = next((a for a in artifacts if a["name"] == "reports" and not a.get("expired")), None)
        if reports is None:
            have = ", ".join(a["name"] for a in artifacts) or "none"
            add(results, False, f"Run #{latest['run_number']} has no artifact named `reports` (its artifacts: {have}). "
                                "Upload junit.xml in an artifact with that name.")
            return out
        with zipfile.ZipFile(io.BytesIO(_download(reports["archive_download_url"], token))) as z:
            names = z.namelist()
        found = any(n.endswith("junit.xml") for n in names)
        add(results, found, f"Run #{latest['run_number']} uploaded junit.xml." if found
            else f"The `reports` artifact of run #{latest['run_number']} has no junit.xml (it holds: {', '.join(names[:5]) or 'nothing'}).")
    except (DiscoverError, KeyError, zipfile.BadZipFile) as e:
        add(results, False, f"Could not check the latest run: {str(e)[:160]}")
    return out


def test(system: str, values: dict) -> dict:
    """Quick yes/no with a plain-language reason. Never saves anything."""
    try:
        if system == "jira":
            site, auth = _jira(values)
            me = _get(f"{site}/rest/api/2/myself", auth=auth)
            n = len(jira_projects(values))
            return {"ok": True, "detail": f"signed in as {me.get('displayName')}; {n} Jira project(s) visible"}
        if system == "github":
            repos = github_repos(values)
            repo = _val(values, "GITHUB_REPO")
            extra = ""
            if repo:
                me = next((r for r in repos if r["key"] == repo), None)
                extra = (f"; {repo} is visible" + ("" if not me or me["can_push"] else " but the token cannot push (needs Contents: Read and write)")
                         if me else f"; WARNING: {repo} is not in the list this token can see")
            return {"ok": True, "detail": f"token works; {len(repos)} repo(s) visible{extra}"}
    except DiscoverError as e:
        return {"ok": False, "detail": str(e)}
    return {"ok": False, "detail": "unknown system"}
