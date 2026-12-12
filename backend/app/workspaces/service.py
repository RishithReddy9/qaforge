"""Creating workspaces, membership, and the set-up health checklist."""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Optional

from sqlalchemy import delete, select

from app.core.config import settings
from app.core.observability import audit
from app.db.models import AppProfile, SyncRun, User, Workspace, WorkspaceMember
from app.db.session import session_scope
from app.workspaces.context import MAPPING_FIELDS, app_url, mapping, set_app_url, source_dir

KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,19}$")
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$")
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,119}$")
WORKFLOW_RE = re.compile(r"^[A-Za-z0-9._-]{1,115}\.ya?ml$|^[A-Za-z0-9._/-]{1,120}$")
REQUIRED_MAPPING = {"confluence_space": "Confluence space", "github_repo": "GitHub repository",
                    "github_branch": "GitHub branch"}


class WorkspaceError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def to_dict(w: Workspace, members: Optional[list[str]] = None) -> dict:
    name = w.key if w.created_by == "system" and w.name == f"{w.key} (default)" else w.name
    d = {"key": w.key, "name": name, "jira_project": w.key, "app_url": app_url(w.key),
         **{f: getattr(w, f) or "" for f in MAPPING_FIELDS}, "created_by": w.created_by, "created_at": w.created_at.isoformat() + "Z"}
    d["configured"] = not missing_settings(d)
    if members is not None:
        d["members"] = members
    return d


def missing_settings(data: dict) -> list[str]:
    return [label for field, label in REQUIRED_MAPPING.items() if not (data.get(field) or "").strip()]


def is_configured(key: str) -> bool:
    with session_scope() as s:
        row = s.get(Workspace, key)
        return row is not None and to_dict(row)["configured"]


def all_keys(*, configured_only: bool = False) -> list[str]:
    if configured_only:
        return [row["key"] for row in list_workspaces() if row["configured"]]
    with session_scope() as s:
        return list(s.scalars(select(Workspace.key).order_by(Workspace.key)))


def list_workspaces(keys: Optional[set] = None) -> list[dict]:
    """All workspaces, or only those in `keys`."""
    with session_scope() as s:
        rows = [to_dict(w) for w in s.scalars(select(Workspace).order_by(Workspace.key))]
    return rows if keys is None else [r for r in rows if r["key"] in keys]


def get(key: str) -> dict:
    with session_scope() as s:
        w = s.get(Workspace, key)
        if w is None:
            raise WorkspaceError("Workspace not found", 404)
        return to_dict(w, _members(s, key))


def _members(s, key: str) -> list[str]:
    return list(s.scalars(select(WorkspaceMember.username).where(WorkspaceMember.workspace_key == key).order_by(WorkspaceMember.username)))


def keys_for(username: str) -> set[str]:
    with session_scope() as s:
        return set(s.scalars(select(WorkspaceMember.workspace_key).where(WorkspaceMember.username == (username or "").lower())))


def _validate(key: str, data: dict) -> dict:
    out = {f: str(data.get(f) or "").strip() for f in MAPPING_FIELDS}
    if out["github_repo"] and not REPO_RE.match(out["github_repo"]):
        raise WorkspaceError("GitHub repository must look like owner/name")
    if out["github_branch"] and (not REF_RE.match(out["github_branch"]) or ".." in out["github_branch"]):
        raise WorkspaceError("That is not a valid branch name")
    if out["github_workflow"] and (not WORKFLOW_RE.match(out["github_workflow"]) or ".." in out["github_workflow"]):
        raise WorkspaceError("Workflow must be a file name such as ui-tests.yml")
    if out["confluence_space"] and not re.match(r"^~?[A-Za-z0-9_]{1,60}$", out["confluence_space"]):
        raise WorkspaceError("Confluence space key may contain only letters, digits and underscores")
    if out["source_path"]:
        from app.onboarding.service import check_path
        try:
            out["source_path"] = str(check_path(out["source_path"]))
        except (PermissionError, FileNotFoundError) as e:
            raise WorkspaceError(str(e))
    return out


def _check_exists(key: str, fields: dict) -> None:
    """With a real system connected, every picked value must exist there: a typo cannot silently point a workspace
    at nothing (or at somebody else's project). Demo (mock) systems are not checked."""
    from app.connections import discover

    def must_contain(label: str, value: str, items: list[dict]) -> None:
        if value and value.lower() not in {str(i["key"]).lower() for i in items}:
            raise WorkspaceError(f"{label} '{value}' was not found with the saved connection")

    try:
        if settings.atlassian_mode == "cloud":
            must_contain("Jira project", key, discover.jira_projects({}))
            must_contain("Confluence space", fields["confluence_space"], discover.confluence_spaces({}))
        if settings.ci_mode == "github" and fields["github_repo"]:
            must_contain("GitHub repository", fields["github_repo"], discover.github_repos({}))
    except discover.DiscoverError as e:
        raise WorkspaceError(f"Could not check the selection against the connected system: {e}", 502)


def _check_url(url) -> str:
    url = str(url or "").strip()
    if url and not re.match(r"^https?://[^\s]{3,500}$", url):
        raise WorkspaceError("Application address must start with http:// or https://")
    return url


def _require_mapping(fields: dict) -> None:
    if missing := missing_settings(fields):
        raise WorkspaceError(f"Configure {', '.join(missing)} before saving the workspace.")


def create(jira_project: str, name: str, data: dict, user: str) -> dict:
    key = (jira_project or "").strip().upper()
    if not KEY_RE.match(key):
        raise WorkspaceError("Pick a Jira project: its key is 2-20 capital letters, digits or underscores")
    fields = _validate(key, data)
    url = _check_url(data.get("app_url"))
    _require_mapping(fields)
    _check_exists(key, fields)
    with session_scope() as s:
        if s.get(Workspace, key):
            raise WorkspaceError(f"A workspace for Jira project {key} already exists", 409)
        w = Workspace(key=key, name=(name or key).strip()[:200], created_by=user, **fields)
        s.add(w)
        s.flush()
        if url:
            set_app_url(key, url)
        out = to_dict(w, [])
    audit(user, "workspace_created", key, fields)
    return out


def update(key: str, name: Optional[str], data: dict, user: str) -> dict:
    """All mapping fields are saved together; a field that is not sent keeps its value."""
    current = get(key)
    data = dict(data)
    supplied_url = data.pop("app_url", None)
    url = current["app_url"] if supplied_url is None else _check_url(supplied_url)
    fields = _validate(key, {**{f: current[f] for f in MAPPING_FIELDS}, **{k: v for k, v in data.items() if v is not None and k in MAPPING_FIELDS}})
    if fields["github_repo"] != current["github_repo"] and not data.get("github_branch"):
        raise WorkspaceError("Choose a branch for the new GitHub repository.")
    _require_mapping(fields)
    _check_exists(key, fields)
    changed = {f: fields[f] for f in MAPPING_FIELDS if fields[f] != current[f]}
    with session_scope() as s:
        w = s.get(Workspace, key)
        if name:
            w.name = name.strip()[:200]
        for f, v in fields.items():
            setattr(w, f, v)
        if supplied_url is not None:
            set_app_url(key, url)
    audit(user, "workspace_updated", key, changed)
    return get(key)


def set_members(key: str, usernames: list[str], user: str) -> list[str]:
    get(key)
    wanted = sorted({u.strip().lower() for u in usernames if u and u.strip()})[:500]
    with session_scope() as s:
        have = set(_members(s, key))
        known = set(s.scalars(select(User.username)))
        unknown = [u for u in wanted if known and u not in known and not settings.gov_trust_proxy_user]
        if unknown:
            raise WorkspaceError(f"No such user: {', '.join(unknown[:5])}")
        s.execute(delete(WorkspaceMember).where(WorkspaceMember.workspace_key == key, WorkspaceMember.username.not_in(wanted)))
        for u in wanted:
            if u not in have:
                s.add(WorkspaceMember(workspace_key=key, username=u, added_by=user))
    audit(user, "workspace_members_set", key, {"added": sorted(set(wanted) - have), "removed": sorted(have - set(wanted))})
    return wanted


def choices() -> dict:
    """What the wizard can pick from, per connected system. A system that cannot be reached reports why."""
    from app.connections import discover
    out: dict = {"jira_projects": [], "confluence_spaces": [], "github_repos": [], "errors": []}

    def load(slot: str, live: bool, fn) -> None:
        if not live:
            return
        try:
            out[slot] = fn({})
        except discover.DiscoverError as e:
            out["errors"].append(f"{slot.replace('_', ' ')}: {e}")

    cloud = settings.atlassian_mode == "cloud"
    load("jira_projects", cloud, discover.jira_projects)
    load("confluence_spaces", cloud, discover.confluence_spaces)
    load("github_repos", settings.ci_mode == "github", discover.github_repos)
    if not cloud:
        out["errors"].append("Connect Jira first, then pick a project.")
    return out


# ------------------------------------------------------------------------------------------------ set-up health
def _reads_quarantine(root: Path) -> bool:
    """Does any test set-up file mention the quarantine list?"""
    names = ("conftest.py", "playwright.config.ts", "playwright.config.js", "jest.config.js", "jest.config.ts", "pytest.ini")
    seen = 0
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".venv", "venv", "dist", "build")]
        for f in files:
            if f in names:
                try:
                    if "quarantine" in Path(folder, f).read_text(encoding="utf-8", errors="ignore").lower():
                        return True
                except OSError:
                    pass
        seen += 1
        if seen > 400:
            break
    return False


def health() -> dict:
    """What is still missing, in the order a person would fix it."""
    from app.llm.providers import get_provider

    items: list[dict] = []

    def add(cid: str, title: str, ok: bool, detail: str, step: int, required: bool = True) -> None:
        items.append({"id": cid, "title": title, "ok": bool(ok), "detail": detail, "step": step, "required": required})

    providers = [p for p in ("genailab", "azure", "groq", "gemini") if get_provider(p).configured]
    add("model", "A real model provider is configured", providers,
        ", ".join(providers) if providers else "set GENAILAB_API_KEY, AZURE_FOUNDRY_API_KEY, GROQ_API_KEY or GEMINI_API_KEY in .env", 1)
    for cid, title, needed in (("jira", "Jira and Confluence", ("ATLASSIAN_SITE_URL", "ATLASSIAN_EMAIL", "ATLASSIAN_API_TOKEN")),
                               ("github", "GitHub", ("GITHUB_ACTIONS_TOKEN",))):
        missing = [k for k in needed if not os.getenv(k)]
        add(cid, f"{title} connected", not missing, "credentials saved" if not missing else f"not connected yet: {', '.join(missing)}", 1)
    spaces = list_workspaces()
    configured = sum(w["configured"] for w in spaces)
    add("workspace", "At least one workspace is configured", configured, f"{configured} configured workspace(s)" if configured else "select and configure a Jira project in the Workspace step", 2)
    with session_scope() as s:
        for w in spaces:
            k = w["key"]
            missing = missing_settings(w)
            add(f"mapping:{k}", f"{k}: project settings", not missing, "configured" if not missing else f"complete {', '.join(missing)}", 2)
            if settings.ci_mode == "github":
                from app.services.ops import ci_inventory

                inventory = ci_inventory(k)
                workflows = inventory["workflows"]
                add(f"ci:{k}", f"{k}: GitHub Actions workflows", bool(workflows) and not inventory["error"],
                    inventory["error"] or (f"{len(workflows)} detected" if workflows else "No workflows detected. You can start working without CI."),
                    2, required=False)
            code = source_dir(k)
            if code and code.is_dir():
                reads = _reads_quarantine(code)
                add(f"quarantine:{k}", f"{k}: tests honour quarantine.json", reads,
                    "the test setup reads quarantine.json" if reads else
                    "the repository's tests do not read quarantine.json, so quarantining a test will not skip it", 2, required=False)
            m = mapping(k)
            if m["managed_source"]:
                have = Path(m["source_path"], ".git").is_dir()
                add(f"code:{k}", f"{k}: code downloaded", have,
                    f"copy of {m['github_repo']}" if have else "not downloaded yet: check Operations → Sync for the reason", 2)
            described = s.scalar(select(AppProfile.id).where(AppProfile.app_key == k, AppProfile.status == "confirmed").limit(1))
            add(f"profile:{k}", f"{k}: application described", described,
                "confirmed" if described else "optional, but the AI writes better tests with it", 4, required=False)
            members = _members(s, k)
            add(f"members:{k}", f"{k}: has members", members or not settings.auth_enabled,
                f"{len(members)} member(s)" if members else "only admins can see it", 3)
            last = s.scalar(select(SyncRun).where(SyncRun.workspace_key == k).order_by(SyncRun.started_at.desc()).limit(1))
            add(f"sync:{k}", f"{k}: data is syncing", bool(last and last.status == "ok"),
                "never synced" if not last else (f"last sync {last.status}" + (f": {last.errors[0][:120]}" if last.errors else "")), 3)
    return {"items": items, "ready": all(i["ok"] for i in items if i["required"]),
            "missing": sum(1 for i in items if not i["ok"] and i["required"])}
