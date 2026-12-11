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
    if _k.startswith(("ATLASSIAN_", "GITHUB_", "AZURE_", "APPLICATIONINSIGHTS_", "CONTENT_SAFETY_",
                      "GUARDRAIL_", "GENAILAB_", "GROQ_", "GEMINI_", "CI_", "JIRA_", "CONFLUENCE_")):
        del os.environ[_k]
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from tests.support import doubles, fake_llm, sample_repo, workspace  # noqa: E402

# The code tools commit to this repository, so it must never be a folder of the developer's.
os.environ["CODE_REPO_PATH"] = str(sample_repo.make(Path(_tmp) / "repos" / "sample"))
fake_llm.install()                                # the application itself has no mock mode; tests swap the provider
doubles.install()                                 # ... and Jira, Confluence and CI


@pytest.fixture(scope="session", autouse=True)
def seeded():
    from app.db.session import init_db
    from app.rag.ingest import ingest_all
    from app.services.ops import sync_ci
    init_db()
    workspace.standard()
    doubles.seed_library("PAY")
    ingest_all("PAY")
    sync_ci("PAY")
    sample_repo.pick_story_branch()
    yield
    from app.mcp_client.gateway import mcp_gateway
    mcp_gateway.shutdown()


@pytest.fixture(autouse=True)
def in_the_sample_workspace(seeded):
    """Many tests call the code directly rather than through a request: they work in the PAY workspace."""
    from app.workspaces import context
    workspace.standard()
    with context.use("PAY"):
        yield


@pytest.fixture()
def library_ws(tmp_path):
    """A second workspace for a product that has nothing to do with payments. Removed afterwards."""
    workspace.ensure("LIB", source_path=str(tmp_path))
    yield tmp_path
    workspace.remove("LIB")
