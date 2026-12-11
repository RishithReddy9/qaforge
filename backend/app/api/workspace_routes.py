"""Workspaces (admin set-up), the set-up health checklist, sync (leads and admins) and measured code coverage."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.connections import discover
from app.coverage import service as coverage
from app.governance.roles import enforced, require_role, resolve_user, role_of
from app.sync import service as sync
from app.workspaces import context as wsx
from app.workspaces import service

router = APIRouter(prefix="/api")


class WorkspaceIn(BaseModel):
    jira_project: str
    name: str = Field(default="", max_length=200)
    confluence_space: str = ""
    github_repo: str = ""
    github_workflow: str = ""
    github_branch: str = ""
    source_path: str = Field(default="", max_length=500)
    app_url: str = Field(default="", max_length=500)
    critical_modules: list[str] = []
    internal_only: bool = False


class WorkspacePatch(BaseModel):
    name: Optional[str] = Field(default=None, max_length=200)
    confluence_space: Optional[str] = None
    github_repo: Optional[str] = None
    github_workflow: Optional[str] = None
    github_branch: Optional[str] = None
    source_path: Optional[str] = Field(default=None, max_length=500)
    app_url: Optional[str] = Field(default=None, max_length=500)
    critical_modules: Optional[list[str]] = None
    internal_only: Optional[bool] = None


REQUIRED = {"github_repo": "a GitHub repository", "app_url": "the application URL"}


def _require(values: dict) -> None:
    missing = [label for field, label in REQUIRED.items() if field in values and not str(values[field] or "").strip()]
    if missing:
        raise HTTPException(422, f"A workspace needs {' and '.join(missing)}.")


class MembersIn(BaseModel):
    members: list[str]


class SyncIn(BaseModel):
    full: bool = False


def _wrap(fn, *a):
    try:
        return fn(*a)
    except service.WorkspaceError as e:
        raise HTTPException(e.status, str(e))


@router.get("/workspaces")
def workspaces(request: Request) -> dict:
    """The workspaces this person may see (admins: all). The browser picks one of these."""
    acc = wsx.access()
    rows = service.list_workspaces(None if acc is None or acc.everything else set(acc.keys))
    user = resolve_user(request)
    return {"workspaces": [{k: r[k] for k in ("key", "name")} for r in rows], "active": acc.active if acc else None,
            "can_manage": role_of(user) == "admin" or not enforced()}


@router.get("/workspaces/choices")
def choices(request: Request) -> dict:
    require_role(request, "admin_actions")
    return service.choices()


@router.get("/workspaces/suggest")
def suggest(request: Request, jira_project: str, name: str = "") -> dict:
    require_role(request, "admin_actions")
    return service.suggest(jira_project, name)


@router.get("/workspaces/{key}")
def workspace(key: str, request: Request) -> dict:
    require_role(request, "admin_actions")
    return _wrap(service.get, key.upper())


@router.get("/workspaces/{key}/github-check")
def github_check(key: str, request: Request) -> list[dict]:
    """What is missing in this workspace's repository, line by line."""
    require_role(request, "admin_actions")                     # it uses the saved GitHub token
    w = _wrap(service.get, key.upper())
    return discover.check_repo(w["github_repo"], w["github_workflow"], w["github_branch"])


@router.post("/workspaces")
def create(body: WorkspaceIn, request: Request) -> dict:
    user = require_role(request, "admin_actions")
    data = body.model_dump()
    _require(data)
    out = _wrap(service.create, data.pop("jira_project"), data.pop("name"), data, user)
    sync.start(out["key"], "manual", user, full=True)          # fetch its data straight away
    return out


@router.patch("/workspaces/{key}")
def update(key: str, body: WorkspacePatch, request: Request) -> dict:
    user = require_role(request, "admin_actions")
    data = body.model_dump()
    _require({k: v for k, v in data.items() if v is not None})          # they can be changed, not removed
    out = _wrap(service.update, key.upper(), data.pop("name"), data, user)
    sync.start(out["key"], "manual", user, full=True)
    return out


@router.put("/workspaces/{key}/members")
def members(key: str, body: MembersIn, request: Request) -> dict:
    user = require_role(request, "admin_actions")
    return {"members": _wrap(service.set_members, key.upper(), body.members, user)}


@router.get("/setup/health")
def health(request: Request) -> dict:
    require_role(request, "admin_actions")
    return service.health()


@router.get("/sync")
def sync_status(request: Request) -> dict:
    require_role(request, "onboarding_approvers")              # leads and admins
    return sync.status(wsx.current())


@router.post("/sync")
def sync_now(body: SyncIn, request: Request) -> dict:
    user = require_role(request, "onboarding_approvers")
    key = wsx.current()
    started = sync.start(key, "manual", user, body.full)
    return {"started": started, "detail": "sync started" if started else "a sync is already running for this workspace"}


@router.get("/code-coverage")
def code_coverage() -> dict:
    """Line coverage measured by CI for this workspace (never estimated)."""
    return coverage.summary(wsx.current())
