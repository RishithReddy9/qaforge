"""A new installation with nothing connected starts, says what is missing, and invents no data."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

FLOW = textwrap.dedent("""
    from app.db.session import init_db
    init_db()
    from app.mcp_client.gateway import mcp_gateway
    for tool, args in (("jira.search", {"limit": 1}), ("ci.list_runs", {})):
        r = mcp_gateway.call("connect_check", tool, args)
        assert "not connected" in r.get("error", ""), (tool, r)
    from app.testing import library
    from app.rag.ingest import ingest_all
    ingest_all("NEW")
    assert library.search("NEW") == []
    from app.workspaces import service
    h = service.health()
    missing = {i["id"] for i in h["items"] if not i["ok"] and i["required"]}
    assert {"jira", "github"} <= missing and not h["ready"], h
    assert service.choices()["jira_projects"] == []
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as web:                     # runs the real start-up
        assert web.get("/health").status_code == 200
        assert web.get("/api/workspaces").json()["workspaces"] == []
        r = web.get("/api/stories")
        assert r.status_code == 409 and "Setup" in r.json()["detail"], r.text
    mcp_gateway.shutdown(); print("FRESH-OK")
""")


def test_nothing_connected_is_said_plainly(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ATLASSIAN_", "GITHUB_", "JIRA_", "CONFLUENCE_", "CODE_REPO"))}
    env.update(QAFORGE_DATA_DIR=str(tmp_path / "data"), QAFORGE_SKIP_DOTENV="1", PYTHONPATH=str(ROOT / "backend"), PYTHONUTF8="1", QAFORGE_AUTH="off")
    r = subprocess.run([sys.executable, "-c", "from tests.support import fake_llm; fake_llm.install()\n" + FLOW], cwd=ROOT / "backend",
                       env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert "FRESH-OK" in r.stdout, (r.stdout + r.stderr)[-4000:]
