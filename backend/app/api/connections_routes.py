"""Connections (Jira/Confluence, TestRail, GitHub Actions) and the guided test drive."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.connections import discover, store, testdrive
from app.governance.roles import require_role, resolve_user

router = APIRouter(prefix="/api")


class SaveIn(BaseModel):
    values: dict = {}


class ResetIn(BaseModel):
    keys: list[str]


class DiscoverIn(BaseModel):
    values: dict = {}
    repo: str = ""
    project: str = ""


@router.get("/connections")
def get_connections() -> dict:
    return store.status()


@router.put("/connections")
def save_connections(body: SaveIn, request: Request) -> dict:
    user = require_role(request, "admin_actions")
    try:
        return store.save(body.values, user)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post("/connections/reset")
def reset_connections(body: ResetIn, request: Request) -> dict:
    user = require_role(request, "admin_actions")
    return store.reset(body.keys, user)


@router.post("/connections/test/{system}")
def test_connection(system: str, body: DiscoverIn) -> dict:
    return discover.test(system, body.values)


@router.post("/connections/discover/{what}")
def discover_what(what: str, body: DiscoverIn) -> list[dict]:
    try:
        if what == "jira_projects":
            return discover.jira_projects(body.values)
        if what == "confluence_spaces":
            return discover.confluence_spaces(body.values)
        if what == "testrail_projects":
            return discover.testrail_projects(body.values)
        if what == "github_repos":
            return discover.github_repos(body.values)
        if what == "github_workflows":
            return discover.github_workflows(body.values, body.repo)
        if what == "github_branches":
            return discover.github_branches(body.values, body.repo)
    except discover.DiscoverError as e:
        raise HTTPException(502, str(e))
    raise HTTPException(404, "unknown list")


# ------------------------------------------------------------------------------------------------ test drive
class ConfirmIn(BaseModel):
    confirm: bool = False


def _guard(fn, *a):
    try:
        return fn(*a)
    except testdrive.NotReady as e:
        raise HTTPException(409, str(e))
    except discover.DiscoverError as e:
        raise HTTPException(502, str(e))


@router.get("/test-drive")
def drive_status() -> dict:
    return testdrive.checklist()


@router.get("/test-drive/preview/{what}")
def drive_preview(what: str) -> dict:
    if what == "jira":
        return _guard(testdrive.preview_jira)
    if what == "github":
        return _guard(testdrive.preview_github)
    raise HTTPException(404, "unknown step")


@router.post("/test-drive/apply/{what}")
def drive_apply(what: str, body: ConfirmIn, request: Request) -> dict:
    user = require_role(request, "admin_actions")
    if not body.confirm:
        raise HTTPException(422, "confirm must be true: review the preview first")
    if what == "jira":
        return _guard(testdrive.apply_jira, user)
    if what == "github":
        return _guard(testdrive.apply_github, user)
    if what == "ci":
        return {"requested": _guard(testdrive.dispatch_ci, user)}
    raise HTTPException(404, "unknown step")


@router.post("/test-drive/ingest")
def drive_ingest(request: Request) -> dict:
    return _guard(testdrive.run_ingest, resolve_user(request))
