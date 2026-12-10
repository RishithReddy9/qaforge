"""Connections (Jira/Confluence, GitHub Actions): saved settings and project discovery."""
from __future__ import annotations


from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.connections import discover, store
from app.governance.roles import require_role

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
def test_connection(system: str, body: DiscoverIn, request: Request) -> dict:
    require_role(request, "admin_actions")       # saved secrets fill blank fields and are sent to the URL in the body
    return discover.test(system, body.values)


@router.post("/connections/discover/{what}")
def discover_what(what: str, body: DiscoverIn, request: Request) -> list[dict]:
    require_role(request, "admin_actions")
    try:
        if what == "jira_projects":
            return discover.jira_projects(body.values)
        if what == "confluence_spaces":
            return discover.confluence_spaces(body.values)
        if what == "github_repos":
            return discover.github_repos(body.values)
        if what == "github_workflows":
            return discover.github_workflows(body.values, body.repo)
        if what == "github_branches":
            return discover.github_branches(body.values, body.repo)
    except discover.DiscoverError as e:
        raise HTTPException(502, str(e))
    raise HTTPException(404, "unknown list")

