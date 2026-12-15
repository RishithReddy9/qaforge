"""Tests run fully offline: a test-only fake model (tests/support/fake_llm.py), temporary data dir, real MCP servers and SQLite."""
import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="qaforge-test-")
os.environ["QAFORGE_DATA_DIR"] = _tmp
os.environ["LLM_CACHE_ENABLED"] = "false"
os.environ["SECURITY_SCAN_ON_SYNC"] = "false"     # tests that want a scan start one themselves
os.environ["SYNC_RETRY_BASE_S"] = "0"
os.environ["QAFORGE_SKIP_DOTENV"] = "1"          # never read the developer's real .env in tests
os.environ["QAFORGE_AUTH"] = "off"                # most tests use the self-asserted name; test_auth.py switches sign-in on for itself
os.environ["PYTHONUTF8"] = "1"                   # child processes print arrows/ticks: keep Windows consoles from breaking them
# Variables that point at real systems must not leak in from the shell either.
for _k in list(os.environ):
    if _k.startswith(("ATLASSIAN_", "JENKINS_", "GITHUB_", "AZURE_", "APPLICATIONINSIGHTS_", "CONTENT_SAFETY_",
                      "GUARDRAIL_", "GENAILAB_", "GROQ_", "GEMINI_", "CI_", "JIRA_", "CONFLUENCE_")):
        del os.environ[_k]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["CODE_REPO_PATH"] = str(Path(__file__).resolve().parents[2] / "sample-app")

import pytest  # noqa: E402

from tests.support import fake_llm, fake_search  # noqa: E402

fake_search.install()
fake_llm.install()                                # the application itself has no mock mode; tests swap the provider

# The browser sends the chosen workspace with every request (X-QAForge-Workspace); test clients do the same by default.
# A test that wants another workspace, or none, passes its own header.
from fastapi.testclient import TestClient as _TestClient  # noqa: E402

_client_init = _TestClient.__init__


def _client_with_workspace(self, *args, headers=None, **kwargs):
    _client_init(self, *args, headers={"X-QAForge-Workspace": "PAY", **(headers or {})}, **kwargs)


_TestClient.__init__ = _client_with_workspace

# The product only talks to real Jira and GitHub. Tests swap in the simulators in tests/doubles/.
from app.mcp_client import gateway as _gateway  # noqa: E402

_servers = _gateway.registry()["servers"]
for _name in ("atlassian", "atlassian_cloud", "ci", "github_actions"):
    _servers.pop(_name, None)
for _name, _file, _ns in (("atlassian", "atlassian_mock.py", ["jira", "confluence"]), ("ci", "ci_mock.py", ["ci"])):
    _servers[_name] = {"transport": "stdio", "command": "python", "args": [f"backend/tests/doubles/{_file}"], "namespaces": _ns}


@pytest.fixture(scope="session", autouse=True)
def seeded():
    from app.db.session import init_db
    from app.rag.ingest import ingest_all
    from app.services.ops import sync_ci
    from tests.support.workspaces import make_workspace
    init_db()
    make_workspace("PAY")                         # there is no default workspace: an admin configures each one
    ingest_all("PAY")
    sync_ci("PAY")
    yield
    from app.mcp_client.gateway import mcp_gateway
    mcp_gateway.shutdown()
