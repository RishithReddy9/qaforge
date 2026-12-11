"""Swaps Jira, Confluence and CI for stand-ins (tests/doubles). Used by the tests and the evals only: the product has
no simulator."""
from __future__ import annotations

import json
from pathlib import Path

DOUBLES = Path(__file__).resolve().parents[1] / "doubles"
SEED = Path(__file__).resolve().parents[3] / "seed"


def install() -> None:
    from app.mcp_client.gateway import registry
    servers = registry()["servers"]
    servers["atlassian"]["args"] = [str(DOUBLES / "atlassian_double.py")]
    servers["ci"]["args"] = [str(DOUBLES / "ci_double.py")]


def seed_library(project: str) -> int:
    """A hand-written suite, like a team that already has tests."""
    from sqlalchemy import select

    from app.db.models import TestCase
    from app.db.session import session_scope
    suites = json.loads((SEED / "test_library.json").read_text(encoding="utf-8"))["suites"]
    added = 0
    with session_scope() as s:
        have = set(s.scalars(select(TestCase.external_id).where(TestCase.project == project)))
        for c in (c for suite in suites.values() for c in suite):
            if c["id"] not in have:
                s.add(TestCase(project=project, case_key=c["id"], external_id=c["id"], title=c["title"], module=c.get("module", ""),
                               priority=c.get("priority", "P2"), steps=c.get("steps", []), expected=c.get("expected", ""),
                               source="human", status="published"))
                added += 1
    return added
