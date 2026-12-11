"""Real Jira + Confluence (Atlassian Cloud) MCP server.

Talks to the Jira Cloud REST API (issues, enhanced JQL search /search/jql, comments, transitions) and the
Confluence Cloud REST API v2 (spaces, pages) with an Atlassian account email + API token.
Env: ATLASSIAN_SITE_URL (https://<you>.atlassian.net), ATLASSIAN_EMAIL, ATLASSIAN_API_TOKEN,
     Which project and space to use comes from the workspace.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import workspace_tools, ws, ws_value  # noqa: E402
from _http import Api, ApiError, html_to_text, parse_acceptance_criteria, strip_ac_block, safe_tools  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("atlassian-cloud")
safe_tools(app)
workspace_tools(app)
SITE = os.getenv("ATLASSIAN_SITE_URL", "").rstrip("/")
FIELDS = ["summary", "description", "issuetype", "status", "priority", "labels", "components", "project", "comment", "assignee", "duedate"]
PRIO_TO_P = {"highest": "P1", "high": "P2", "medium": "P3", "low": "P4", "lowest": "P4"}
P_TO_PRIO = {"P1": "Highest", "P2": "High", "P3": "Medium", "P4": "Low"}
_api: Api | None = None


def connected() -> None:
    if not (SITE and os.getenv("ATLASSIAN_EMAIL") and os.getenv("ATLASSIAN_API_TOKEN")):
        raise ApiError("Jira is not connected: an admin adds the site URL, email and API token in Setup")


def api() -> Api:
    global _api
    connected()
    if _api is None:
        _api = Api(SITE, os.getenv("ATLASSIAN_EMAIL", ""), os.getenv("ATLASSIAN_API_TOKEN", ""))
    return _api


def jira_project() -> str:
    connected()
    key = ws_value("jira_project", "JIRA_PROJECT_KEY")
    if not re.match(r"^[A-Za-z][A-Za-z0-9_]*$", key or ""):
        raise ApiError("this workspace has no valid Jira project")
    return key


def space_key() -> str:
    return ws_value("confluence_space", "CONFLUENCE_SPACE_KEY")


def _own(key: str) -> str:
    """An issue key from another project is refused, so one workspace cannot read or change another's tickets."""
    if ws() is not None and key.split("-")[0].upper() != jira_project().upper():
        raise ApiError(f"{key} does not belong to Jira project {jira_project()}")
    return key


def _module(f: dict) -> str:
    comps = [c.get("name") for c in f.get("components") or []]
    labels = f.get("labels") or []
    mod = next((l for l in labels if "." in l), None)
    return comps[0] if comps else (mod or (labels[0] if labels else ""))


def normalize(issue: dict, with_comments: bool = True) -> dict:
    f = issue.get("fields", {})
    desc = f.get("description") or ""
    if isinstance(desc, dict):  # ADF (v3) safety net: flatten text nodes
        desc = " ".join(re.findall(r'"text":\s*"([^"]*)"', str(desc).replace("'", '"')))
    itype = (f.get("issuetype") or {}).get("name", "Task")
    labels = f.get("labels") or []
    kind = "Bug" if itype.lower() == "bug" or "bug" in labels else ("Story" if itype.lower() in ("story", "task") else itype)
    status = (f.get("status") or {}).get("name", "")
    if "ready-for-qa" in labels and status.lower() in ("to do", "in progress", "backlog", "selected for development"):
        status = "Ready for QA"
    # Done is a status CATEGORY: teams name the status itself "Closed", "Resolved", "Released" or anything else
    done = ((f.get("status") or {}).get("statusCategory") or {}).get("key") == "done"
    out = {"key": issue["key"], "type": kind, "summary": f.get("summary", ""), "done": done,
           "description": strip_ac_block(desc),
           "acceptance_criteria": parse_acceptance_criteria(desc), "status": status,
           "priority": PRIO_TO_P.get(((f.get("priority") or {}).get("name") or "").lower(), "P3"),
           "module": _module(f), "labels": labels, "project": (f.get("project") or {}).get("key", ""),
           # Jira Cloud leaves the email out when the person's privacy settings hide it
           "assignee": {"name": (f.get("assignee") or {}).get("displayName", ""), "email": (f.get("assignee") or {}).get("emailAddress", "")},
           "due": f.get("duedate") or "",
           "links": {}, "comments": []}
    if with_comments:
        for c in ((f.get("comment") or {}).get("comments") or []):
            body = c.get("body") or ""
            if isinstance(body, dict):
                body = " ".join(re.findall(r'"text":\s*"([^"]*)"', str(body).replace("'", '"')))
            out["comments"].append({"author": (c.get("author") or {}).get("displayName", "user"), "body": body,
                                    "created": c.get("created", "")})
    return out


def search(jql: str, limit: int = 100) -> list[dict]:
    """Enhanced JQL search (POST /rest/api/2/search/jql) with nextPageToken pagination."""
    issues, token = [], None
    while True:
        body = {"jql": jql, "fields": FIELDS, "maxResults": min(100, limit - len(issues))}
        if token:
            body["nextPageToken"] = token
        res = api().post("/rest/api/2/search/jql", json=body)
        issues += res.get("issues", [])
        token = res.get("nextPageToken")
        if not token or res.get("isLast") or len(issues) >= limit:
            return issues


def _err(e: Exception) -> dict:
    return {"error": str(e)}


@app.tool()
def jira_get_issue(key: str) -> dict:
    """Get a Jira issue (story or bug) with acceptance criteria and comments."""
    try:
        return normalize(api().get(f"/rest/api/2/issue/{_own(key)}", params={"fields": ",".join(FIELDS)}))
    except ApiError as e:
        return _err(e)


@app.tool()
def jira_search(query: str = "", type: str = "", module: str = "", status: str = "", limit: int = 50) -> dict:
    """Search issues by free text, type (Story/Bug), module (component/label) and status."""
    clauses = [f'project = "{jira_project()}"']
    if type:
        clauses.append("issuetype = Bug" if type.lower() == "bug" else "issuetype != Bug")
    if module:
        clauses.append(f'(labels = "{module}" OR component = "{module}")')
    if status:
        clauses.append(f'status = "{status}"')
    if query:
        clauses.append(f'text ~ "{query.replace(chr(34), "")}"')
    try:
        issues = [normalize(i, with_comments=False) for i in search(" AND ".join(clauses) + " ORDER BY key", limit)]
    except ApiError as e:
        return _err(e)
    return {"issues": [{k: i[k] for k in ("key", "type", "summary", "status", "module", "priority")} for i in issues],
            "total": len(issues)}


@app.tool()
def jira_list_all(project: str = "", updated_since_minutes: int = 0) -> dict:
    """Issues in the project (used for sync). updated_since_minutes > 0 returns only recent changes."""
    try:
        key = jira_project() if ws() is not None else (project or jira_project())
        recent = f" AND updated >= -{int(updated_since_minutes)}m" if updated_since_minutes else ""   # relative: no time-zone traps
        return {"issues": [normalize(i) for i in search(f'project = "{key}"{recent} ORDER BY key', 1000)]}
    except ApiError as e:
        return {**_err(e), "issues": []}


@app.tool()
def jira_add_comment(key: str, body: str, author: str = "qaforge-bot") -> dict:
    """Add a comment to an issue."""
    try:
        api().post(f"/rest/api/2/issue/{_own(key)}/comment", json={"body": f"[{author}] {body}"})
        return {"ok": True, "key": key}
    except ApiError as e:
        return _err(e)


@app.tool()
def jira_create_issue(summary: str, description: str, type: str = "Bug", priority: str = "P2",
                      module: str = "", labels: list[str] | None = None, project: str = "") -> dict:
    """Create a Jira issue (used by the Bug Reporter after human approval)."""
    fields = {"project": {"key": jira_project() if ws() is not None else (project or jira_project())}, "summary": summary[:250], "description": description,
              "issuetype": {"name": type}, "labels": [l.replace(" ", "-") for l in ([module] if module else []) + (labels or [])],
              "priority": {"name": P_TO_PRIO.get(priority, "Medium")}}
    for attempt in range(3):
        try:
            res = api().post("/rest/api/2/issue", json={"fields": fields})
            return {"ok": True, "key": res.get("key"), "url": f"{SITE}/browse/{res.get('key')}"}
        except ApiError as e:
            msg = str(e)
            if "priority" in msg and "priority" in fields:       # priority not on the create screen
                fields.pop("priority")
            elif "issuetype" in msg and fields["issuetype"]["name"] != "Task":  # no Bug type in this project
                fields["issuetype"] = {"name": "Task"}
                fields["labels"].append("bug")
            else:
                return _err(e)
    return {"error": "could not create issue"}


@app.tool()
def jira_transition(key: str, status: str) -> dict:
    """Move an issue to a status (by transition or target status name)."""
    try:
        ts = api().get(f"/rest/api/2/issue/{_own(key)}/transitions").get("transitions", [])
        t = next((t for t in ts if t["name"].lower() == status.lower() or t["to"]["name"].lower() == status.lower()), None)
        if not t:
            return {"error": f"No transition to '{status}'. Available: {[t['to']['name'] for t in ts]}"}
        api().post(f"/rest/api/2/issue/{key}/transitions", json={"transition": {"id": t["id"]}})
        return {"ok": True, "key": key, "status": t["to"]["name"]}
    except ApiError as e:
        return _err(e)


# --------------------------------------------------------------------------- Confluence v2
def _space_id() -> str:
    space = space_key()
    if not space:
        raise ApiError("this workspace has no Confluence space")
    res = api().get("/wiki/api/v2/spaces", params={"keys": space})
    items = res.get("results", [])
    if not items:
        raise ApiError(f"Confluence space '{space}' not found")
    return items[0]["id"]


def _page(p: dict) -> dict:
    body = ((p.get("body") or {}).get("storage") or {}).get("value", "")
    return {"id": str(p["id"]), "title": p.get("title", ""), "body": html_to_text(body)}


@app.tool()
def confluence_search(query: str = "", updated_since_minutes: int = 0) -> dict:
    """List / search pages in the workspace's space. updated_since_minutes > 0 returns only recently changed pages."""
    connected()
    if not space_key():
        return {"pages": []}
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=updated_since_minutes)).isoformat() if updated_since_minutes else ""
    try:
        sid = _space_id()
        pages, cursor = [], None
        while True:
            params = {"body-format": "storage", "limit": 50, **({"sort": "-modified-date"} if cutoff else {})}
            if cursor:
                params["cursor"] = cursor
            res = api().get(f"/wiki/api/v2/spaces/{sid}/pages", params=params)
            batch = res.get("results", [])
            changed = [p for p in batch if not cutoff or ((p.get("version") or {}).get("createdAt", "9999")[:19] >= cutoff[:19])]
            pages += [_page(p) for p in changed]
            nxt = (res.get("_links") or {}).get("next", "")
            m = re.search(r"cursor=([^&]+)", nxt)
            if not m or (cutoff and len(changed) < len(batch)):      # newest first: the rest is older
                break
            cursor = m.group(1)
    except ApiError as e:
        return {**_err(e), "pages": []}
    q = [w for w in query.lower().split() if len(w) > 2]
    return {"pages": [p for p in pages if not q or all(w in (p["title"] + p["body"]).lower() for w in q)]}


@app.tool()
def confluence_get_page(page_id: str) -> dict:
    """Get a Confluence page by id."""
    try:
        return _page(api().get(f"/wiki/api/v2/pages/{page_id}", params={"body-format": "storage"}))
    except ApiError as e:
        return _err(e)


if __name__ == "__main__":
    app.run()
