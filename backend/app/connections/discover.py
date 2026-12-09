"""Read-only calls that list what the saved (or just-typed) credentials can see, so people pick from lists instead of typing keys."""
from __future__ import annotations

import os
from typing import Any, Optional

import httpx

from app.aitest import targets as _targets
from app.connections.store import ALL_KEYS, effective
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
        _targets._guard_host(host)
    except _targets.TargetError as e:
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


def testrail_projects(values: dict) -> list[dict]:
    url, user, key = _val(values, "TESTRAIL_URL").rstrip("/"), _val(values, "TESTRAIL_USER"), _val(values, "TESTRAIL_API_KEY")
    if not (url and user and key):
        raise DiscoverError("enter the TestRail URL, user and API key first")
    d = _get(f"{url}/index.php?/api/v2/get_projects", auth=(user, key))
    rows = d.get("projects", d) if isinstance(d, dict) else d
    return [{"key": p["name"], "name": p["name"], "id": p["id"]} for p in rows if not p.get("is_completed")]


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


def test(system: str, values: dict) -> dict:
    """Quick yes/no with a plain-language reason. Never saves anything."""
    try:
        if system == "jira":
            site, auth = _jira(values)
            me = _get(f"{site}/rest/api/2/myself", auth=auth)
            n = len(jira_projects(values))
            return {"ok": True, "detail": f"signed in as {me.get('displayName')}; {n} Jira project(s) visible"}
        if system == "testrail":
            n = len(testrail_projects(values))
            return {"ok": True, "detail": f"signed in; {n} TestRail project(s) visible"}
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
