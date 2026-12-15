"""Evals run on the demo data: the Jira/CI test doubles and the sample app, never a real Jira or GitHub.

Import this and call use_doubles() before any tool call. Run it as a script to load the demo data (CI does this)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
EVAL_PROJECT = os.getenv("EVAL_PROJECT", "PAY")


def use_doubles() -> None:
    from app.mcp_client import gateway

    servers = gateway.registry()["servers"]
    for name in ("atlassian_cloud", "github_actions"):
        servers.pop(name, None)
    for name, file, namespaces in (("atlassian", "atlassian_mock.py", ["jira", "confluence"]), ("ci", "ci_mock.py", ["ci"])):
        servers[name] = {"transport": "stdio", "command": "python", "args": [f"backend/tests/doubles/{file}"], "namespaces": namespaces}


if __name__ == "__main__":
    use_doubles()
    from app.db.models import Workspace
    from app.db.session import init_db, session_scope
    from app.mcp_client.gateway import mcp_gateway
    from app.rag.ingest import ingest_all
    from app.services.ops import sync_ci

    init_db()
    with session_scope() as session:
        session.merge(Workspace(key=EVAL_PROJECT, name="Synthetic eval fixture", source_path=str(ROOT / "sample-app"), created_by="evals"))
    try:
        result = ingest_all(EVAL_PROJECT)
        if result.get("errors"):
            sys.exit("Knowledge sync failed: " + "; ".join(result["errors"]))
        sync_ci(EVAL_PROJECT)
    finally:
        mcp_gateway.shutdown()
    print("demo data loaded")
