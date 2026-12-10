"""One-time application onboarding endpoints."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.governance.roles import require_role, resolve_user
from app.onboarding import service
from app.workspaces import context as wsx

router = APIRouter(prefix="/api/onboarding")


class DraftIn(BaseModel):
    app_key: str
    path: str = ""                      # empty = the workspace's own code
    name: str = ""
    repo_url: str = ""
    base_url: str = ""


class ProfileIn(BaseModel):
    profile: dict


class ConfirmIn(BaseModel):
    note: str = ""


class VerifyIn(BaseModel):
    check_url: bool = False


@router.get("/apps")
def apps() -> list[dict]:
    acc = wsx.access()
    return [a for a in service.list_apps() if acc is None or acc.allows(a["app_key"])]


def _own_profile(pid: str) -> dict:
    """A profile, only if its application belongs to a workspace the caller may see."""
    try:
        prof = service.get(pid)
    except KeyError:
        raise HTTPException(404, "profile not found")
    wsx.check(prof["app_key"], "profile not found")
    return prof


@router.get("/roots")
def roots() -> dict:
    return {"allowed_roots": [str(r) for r in service.allowed_roots()]}


@router.post("/apps/draft")
def draft(body: DraftIn, request: Request) -> dict:
    user = require_role(request, "onboarding_approvers")      # reads a folder on the server and sends a summary to the model
    key = "".join(ch for ch in body.app_key.strip().upper() if ch.isalnum() or ch in "-_")[:40]
    if not key:
        raise HTTPException(422, "app_key is required")
    wsx.check(key, "No workspace with that key")
    own = wsx.source_dir(key)
    path = body.path.strip() or (str(own) if own else "")
    if not path or (not body.path.strip() and not own.is_dir()):
        raise HTTPException(422, "This workspace has no code yet. Give it a repository in Setup and wait for the sync to finish.")
    acc = wsx.access()
    if acc is not None and not acc.everything and (own is None or Path(path).resolve() != own.resolve()):
        raise HTTPException(403, "Only an admin can scan a folder other than the workspace's own code.")
    repo = wsx.mapping(key)["github_repo"]
    repo_url = body.repo_url or (f"https://github.com/{repo}" if repo else "")
    try:
        return service.draft(key, path, user, repo_url, body.name, body.base_url)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))


@router.get("/profiles/{pid}")
def get_profile(pid: str) -> dict:
    return _own_profile(pid)


@router.put("/profiles/{pid}")
def update(pid: str, body: ProfileIn, request: Request) -> dict:
    require_role(request, "onboarding_approvers")
    _own_profile(pid)
    try:
        return service.update_draft(pid, body.profile, resolve_user(request))
    except KeyError:
        raise HTTPException(404, "profile not found")
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/profiles/{pid}/confirm")
def confirm(pid: str, body: ConfirmIn, request: Request) -> dict:
    require_role(request, "onboarding_approvers")
    _own_profile(pid)
    try:
        return service.confirm(pid, resolve_user(request), body.note)
    except KeyError:
        raise HTTPException(404, "profile not found")
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/profiles/{pid}/verify")
def verify(pid: str, body: VerifyIn, request: Request) -> list[dict]:
    require_role(request, "onboarding_approvers")             # can make the server fetch the profile's URL
    _own_profile(pid)
    try:
        return service.verify(pid, body.check_url)
    except KeyError:
        raise HTTPException(404, "profile not found")


@router.post("/apps/{key}/revise")
def revise(key: str, request: Request) -> dict:
    require_role(request, "onboarding_approvers")
    wsx.check(key)
    try:
        return service.revise(key, resolve_user(request))
    except KeyError:
        raise HTTPException(404, "this app has no confirmed profile yet")


@router.get("/apps/{key}/versions")
def versions(key: str) -> list[dict]:
    wsx.check(key)
    return service.versions(key)


@router.get("/apps/{key}/active")
def active(key: str) -> Optional[dict]:
    wsx.check(key)
    return service.active(key)


@router.get("/apps/{key}/drift")
def drift(key: str) -> dict:
    wsx.check(key)
    try:
        return service.drift(key)
    except KeyError:
        raise HTTPException(404, "this app has no confirmed profile yet")
