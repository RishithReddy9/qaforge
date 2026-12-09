"""One-time application onboarding endpoints."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.governance.roles import require_role, resolve_user
from app.onboarding import service

router = APIRouter(prefix="/api/onboarding")


class DraftIn(BaseModel):
    app_key: str
    path: str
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
    return service.list_apps()


@router.get("/roots")
def roots() -> dict:
    return {"allowed_roots": [str(r) for r in service.allowed_roots()]}


@router.post("/apps/draft")
def draft(body: DraftIn, request: Request) -> dict:
    user = resolve_user(request)
    key = "".join(ch for ch in body.app_key.strip().upper() if ch.isalnum() or ch in "-_")[:40]
    if not key:
        raise HTTPException(422, "app_key is required")
    try:
        return service.draft(key, body.path, user, body.repo_url, body.name, body.base_url)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))


@router.get("/profiles/{pid}")
def get_profile(pid: str) -> dict:
    try:
        return service.get(pid)
    except KeyError:
        raise HTTPException(404, "profile not found")


@router.put("/profiles/{pid}")
def update(pid: str, body: ProfileIn, request: Request) -> dict:
    try:
        return service.update_draft(pid, body.profile, resolve_user(request))
    except KeyError:
        raise HTTPException(404, "profile not found")
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/profiles/{pid}/confirm")
def confirm(pid: str, body: ConfirmIn, request: Request) -> dict:
    require_role(request, "onboarding_approvers")
    try:
        return service.confirm(pid, resolve_user(request), body.note)
    except KeyError:
        raise HTTPException(404, "profile not found")
    except ValueError as e:
        raise HTTPException(409, str(e))


@router.post("/profiles/{pid}/verify")
def verify(pid: str, body: VerifyIn) -> list[dict]:
    try:
        return service.verify(pid, body.check_url)
    except KeyError:
        raise HTTPException(404, "profile not found")


@router.post("/apps/{key}/revise")
def revise(key: str, request: Request) -> dict:
    try:
        return service.revise(key, resolve_user(request))
    except KeyError:
        raise HTTPException(404, "this app has no confirmed profile yet")


@router.get("/apps/{key}/versions")
def versions(key: str) -> list[dict]:
    return service.versions(key)


@router.get("/apps/{key}/active")
def active(key: str) -> Optional[dict]:
    return service.active(key)


@router.get("/apps/{key}/drift")
def drift(key: str) -> dict:
    try:
        return service.drift(key)
    except KeyError:
        raise HTTPException(404, "this app has no confirmed profile yet")
