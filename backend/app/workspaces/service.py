"""Creating workspaces, membership, suggestions for the set-up wizard and the set-up health checklist."""
from __future__ import annotations

import os
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from sqlalchemy import delete, select
from sqlalchemy.orm import object_session

from app.core.config import ROOT_DIR, settings
from app.core.observability import audit
from app.db.models import (AppProfile, AuditEvent, SyncRun, User, Workspace, WorkspaceDataPolicy, WorkspaceMember,
                           WorkspaceSettings)
from app.db.session import session_scope
from app.workspaces.context import MAPPING_FIELDS, mapping

KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,19}$")
REPO_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$")
REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,119}$")
MODULE_RE = re.compile(r"^[A-Za-z0-9_.*-]{1,120}$")
WORKFLOW_RE = re.compile(r"^[A-Za-z0-9._-]{1,115}\.ya?ml$|^[A-Za-z0-9._/-]{1,120}$")


class WorkspaceError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def to_dict(w: Workspace, members: Optional[list[str]] = None) -> dict:
    extra = object_session(w).get(WorkspaceSettings, w.key)
    d = {"key": w.key, "name": w.name, "jira_project": w.key,
         **{f: getattr(w, f) or "" for f in MAPPING_FIELDS},
         "app_url": (extra.app_url if extra else "") or "", "critical_modules": list((extra.critical_modules if extra else None) or []),
         "internal_only": bool((policy := object_session(w).get(WorkspaceDataPolicy, w.key)) and policy.internal_only),
         "created_by": w.created_by, "created_at": w.created_at.isoformat() + "Z"}
    if members is not None:
        d["members"] = members
    return d


def all_keys() -> list[str]:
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
    """With a system connected, every picked value must exist there: a typo cannot silently point a workspace
    at nothing (or at somebody else's project)."""
    from app.connections import discover, store

    def must_contain(label: str, value: str, items: list[dict]) -> None:
        if value and value.lower() not in {str(i["key"]).lower() for i in items}:
            raise WorkspaceError(f"{label} '{value}' was not found with the saved connection")

    try:
        if store.jira_connected():
            must_contain("Jira project", key, discover.jira_projects({}))
            must_contain("Confluence space", fields["confluence_space"], discover.confluence_spaces({}))
        if store.github_connected() and fields["github_repo"]:
            must_contain("GitHub repository", fields["github_repo"], discover.github_repos({}))
    except discover.DiscoverError as e:
        raise WorkspaceError(f"Could not check the selection against the connected system: {e}", 502)


def _is_web_address(url: str) -> bool:
    """http(s) with a host, and no user name or password in it (they would end up in logs and prompts)."""
    try:
        parts = urlsplit(url)
        return (parts.scheme in ("http", "https") and bool(parts.hostname) and parts.username is None
                and parts.password is None and not any(c.isspace() for c in url))
    except ValueError:
        return False


def _validate_settings(data: dict) -> dict:
    """The settings kept beside the mapping. Only the ones that were sent are returned."""
    out: dict = {}
    if data.get("app_url") is not None:
        url = str(data["app_url"]).strip()
        if url and (len(url) > 500 or not _is_web_address(url)):
            raise WorkspaceError("Application URL must start with http:// or https:// and contain no password")
        out["app_url"] = url
    if data.get("critical_modules") is not None:
        modules = [str(m).strip() for m in data["critical_modules"] if str(m).strip()]
        if len(modules) > 50 or not all(MODULE_RE.match(m) for m in modules):
            raise WorkspaceError("Critical modules are module names such as billing or billing.*")
        out["critical_modules"] = modules
    if data.get("internal_only") is not None:
        out["internal_only"] = bool(data["internal_only"])
    return out


def _save_settings(s, key: str, values: dict) -> None:
    values = dict(values)
    if "internal_only" in values:
        policy = s.get(WorkspaceDataPolicy, key)
        if policy is None:
            policy = WorkspaceDataPolicy(workspace_key=key)
            s.add(policy)
        policy.internal_only = values.pop("internal_only")
    row = s.get(WorkspaceSettings, key)
    if row is None:
        row = WorkspaceSettings(workspace_key=key)
        s.add(row)
    for name, value in values.items():
        setattr(row, name, value)


def create(jira_project: str, name: str, data: dict, user: str) -> dict:
    key = (jira_project or "").strip().upper()
    if not KEY_RE.match(key):
        raise WorkspaceError("Pick a Jira project: its key is 2-20 capital letters, digits or underscores")
    fields = _validate(key, data)
    extra = _validate_settings(data)
    _check_exists(key, fields)
    with session_scope() as s:
        if s.get(Workspace, key):
            raise WorkspaceError(f"A workspace for Jira project {key} already exists", 409)
        w = Workspace(key=key, name=(name or key).strip()[:200], created_by=user, **fields)
        s.add(w)
        _save_settings(s, key, extra)
        s.flush()
        out = to_dict(w, [])
    audit(user, "workspace_created", key, {**fields, **extra})
    return out


def update(key: str, name: Optional[str], data: dict, user: str) -> dict:
    """All mapping fields are saved together; a field that is not sent keeps its value."""
    current = get(key)
    fields = _validate(key, {**{f: current[f] for f in MAPPING_FIELDS},
                             **{k: v for k, v in data.items() if v is not None and k in MAPPING_FIELDS}})
    extra = _validate_settings(data)
    _check_exists(key, fields)
    changed = {f: fields[f] for f in MAPPING_FIELDS if fields[f] != current[f]}
    changed.update({k: v for k, v in extra.items() if v != current[k]})
    with session_scope() as s:
        w = s.get(Workspace, key)
        if name:
            w.name = name.strip()[:200]
        for f, v in fields.items():
            setattr(w, f, v)
        _save_settings(s, key, extra)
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


COPIED = "workspace_settings_copied_from_env"
_OLD_ENV = {"confluence_space": "CONFLUENCE_SPACE_KEY", "github_repo": "GITHUB_REPO", "github_workflow": "GITHUB_WORKFLOW",
            "github_branch": "GITHUB_BRANCH", "source_path": "CODE_REPO_PATH"}


def adopt_env_settings() -> Optional[str]:
    """One-time upgrade. There used to be a default workspace that read its repository settings from .env: copy them
    onto it, so it keeps working now that every workspace holds its own. Returns the workspace it changed."""
    key = (os.getenv("QAFORGE_DEFAULT_PROJECT") or os.getenv("JIRA_PROJECT_KEY") or "").strip().upper()
    copied: dict = {}
    with session_scope() as s:
        w = s.get(Workspace, key) if key else None
        if w is None or s.scalar(select(AuditEvent.id).where(AuditEvent.action == COPIED, AuditEvent.target == key).limit(1)):
            return None
        for field, name in _OLD_ENV.items():
            value = os.getenv(name, "").strip()
            if value and field == "source_path":
                folder = (ROOT_DIR / value).resolve()           # an absolute value stays as it is
                value = str(folder) if folder.is_dir() else ""
            if value and not getattr(w, field):
                setattr(w, field, value)
                copied[field] = value
        if w.name == f"{key} (default)":
            w.name = key
    audit("system", COPIED, key, copied)
    return key if copied else None


# ------------------------------------------------------------------------------------------------ suggestions
def _score(candidate: str, key: str, name: str) -> float:
    c = re.sub(r"[^a-z0-9]", "", candidate.lower().split("/")[-1])
    k, n = key.lower(), re.sub(r"[^a-z0-9]", "", (name or "").lower())
    if not c:
        return 0.0
    if c == k or (n and c == n):
        return 1.0
    if n and (n in c or c in n):
        return 0.85
    if len(k) >= 3 and (c.startswith(k) or k in c):
        return 0.75
    return SequenceMatcher(None, c, n or k).ratio() * 0.7


def best_match(options: list[dict], key: str, name: str) -> Optional[str]:
    """The option whose key or name looks like the Jira project, or None when nothing is close enough."""
    scored = [(max(_score(str(o["key"]), key, name), _score(str(o.get("name", "")), key, name)), str(o["key"])) for o in options]
    top = max(scored, default=(0.0, ""))
    return top[1] if top[0] >= 0.5 else None


def choices() -> dict:
    """What the wizard can pick from, per connected system. A system that cannot be reached says why."""
    from app.connections import discover, store
    out: dict = {"jira_projects": [], "confluence_spaces": [], "github_repos": [], "errors": []}

    def load(slot: str, fn) -> None:
        try:
            out[slot] = fn({})
        except discover.DiscoverError as e:
            out["errors"].append(f"{slot.replace('_', ' ')}: {e}")

    if store.jira_connected():
        load("jira_projects", discover.jira_projects)
        load("confluence_spaces", discover.confluence_spaces)
    else:
        out["errors"].append("Jira is not connected yet: do step 1 first.")
    if store.github_connected():
        load("github_repos", discover.github_repos)
    else:
        out["errors"].append("GitHub is not connected yet: do step 1 first.")
    return out


def suggest(jira_project: str, name: str = "") -> dict:
    c = choices()
    key = jira_project.strip().upper()
    name = name or next((p["name"] for p in c["jira_projects"] if p["key"] == key), "")
    repo = best_match(c["github_repos"], key, name)
    default_branch = next((r.get("default_branch", "main") for r in c["github_repos"] if r["key"] == repo), "")
    return {"name": name or key,
            "suggested": {"confluence_space": best_match(c["confluence_spaces"], key, name),
                          "github_repo": repo, "github_branch": default_branch or None}, "choices": c}


# ------------------------------------------------------------------------------------------------ set-up health
def health() -> dict:
    """What is still missing, in the order a person would fix it."""
    from app.connections import store
    from app.llm.providers import get_provider

    items: list[dict] = []

    def add(cid: str, title: str, ok: bool, detail: str, step: int, required: bool = True) -> None:
        items.append({"id": cid, "title": title, "ok": bool(ok), "detail": detail, "step": step, "required": required})

    providers = [p for p in ("genailab", "azure", "groq", "gemini") if get_provider(p).configured]
    add("model", "A real model provider is configured", providers,
        ", ".join(providers) if providers else "set GENAILAB_API_KEY, AZURE_FOUNDRY_API_KEY, GROQ_API_KEY or GEMINI_API_KEY in .env", 1)
    for cid, title in (("jira", "Jira and Confluence"), ("github", "GitHub")):
        missing = [k for k in store.SYSTEMS[cid] if not os.getenv(k)]
        add(cid, f"{title} connected", not missing, "credentials saved" if not missing else f"missing: {', '.join(missing)}", 1)
    spaces = list_workspaces()
    add("workspace", "A workspace exists", spaces, f"{len(spaces)} workspace(s)", 2)
    with session_scope() as s:
        for w in spaces:
            k = w["key"]
            wanted = [("confluence_space", "Confluence space", store.jira_connected()), ("github_repo", "repository", True),
                      ("app_url", "application URL", True)]
            gaps = [label for f, label, needed in wanted if needed and not w[f]]
            add(f"mapping:{k}", f"{k}: mapping is complete", not gaps, "complete" if not gaps else f"not set: {', '.join(gaps)}", 2)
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
