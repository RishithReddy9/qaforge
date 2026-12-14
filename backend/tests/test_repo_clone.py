"""QAForge's own copy of a workspace's repository, and onboarding that uses it."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db.models import Workspace, WorkspaceMember
from app.db.session import session_scope
from app.main import app
from app.mcp_client.gateway import mcp_gateway
from app.sync import service as sync
from app.workspaces import context as wsx
from app.workspaces import repo, service as workspaces
from tests.test_auth import H, _client_for, no_mfa, on, setup_admin  # noqa: F401  (`on` switches sign-in on)
from tests.support.workspaces import MAPPING  # noqa: E402

KEY = "CLONE"
TOKEN = "ghp_CLONETOKEN1234567890abcdefgh"


def git(cwd: Path, *args: str) -> str:
    r = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=T", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        sync.wait_idle(KEY)
        with session_scope() as s:
            s.execute(delete(Workspace).where(Workspace.key != "PAY"))      # PAY is the configured workspace every test shares
            s.execute(delete(WorkspaceMember))
        if (repo.root() / KEY).exists():
            repo._remove(repo.root() / KEY)
    wipe()
    yield
    wipe()


@pytest.fixture()
def github(tmp_path, monkeypatch):
    """A bare repository standing in for github.com/demo/shop, plus a developer's clone to push changes from."""
    bare = tmp_path / "hub" / "demo" / "shop.git"
    bare.mkdir(parents=True)
    git(bare, "init", "-q", "--bare", "-b", "main")
    dev = tmp_path / "dev"
    git(tmp_path, "clone", "-q", str(bare), str(dev))
    (dev / "app.py").write_text("def pay(amount):\n    return amount\n", encoding="utf-8")
    git(dev, "checkout", "-q", "-B", "main")
    git(dev, "add", "-A")
    git(dev, "commit", "-qm", "first")
    git(dev, "push", "-q", "-u", "origin", "main")
    monkeypatch.setenv("GITHUB_CLONE_URL", str(tmp_path / "hub"))
    monkeypatch.setenv("GITHUB_ACTIONS_TOKEN", TOKEN)
    monkeypatch.delenv("CODE_REPO_PATH", raising=False)
    # saving a workspace checks the repository exists on GitHub: answer from the local stand-in, never the network
    from app.connections import discover
    monkeypatch.setattr(discover, "github_repos", lambda values: [{"key": "demo/shop"}, {"key": "demo/does-not-exist"}])
    return type("G", (), {"dev": dev, "bare": bare})


def push(g, name: str, text: str) -> None:
    (g.dev / name).write_text(text, encoding="utf-8")
    git(g.dev, "add", "-A")
    git(g.dev, "commit", "-qm", name)
    git(g.dev, "push", "-q")


def test_a_repository_is_cloned_and_then_kept_up_to_date(github):
    workspaces.create(KEY, "Clone", {**MAPPING, "github_repo": "demo/shop"}, "ada")
    first = repo.ensure(KEY)
    folder = Path(first["path"])
    assert first["managed"] and (folder / "app.py").exists() and wsx.source_dir(KEY) == folder

    git(folder, "branch", "qaforge/waiting-to-be-pushed")
    push(github, "refunds.py", "LIMIT = 3\n")
    repo.ensure(KEY)
    assert (folder / "refunds.py").exists()
    assert "qaforge/waiting-to-be-pushed" in git(folder, "branch", "--list")        # approved work is not thrown away
    with wsx.use(KEY):
        assert "refunds.py" in mcp_gateway.call("ingestion", "code.list_files", {})["files"]


def test_the_token_is_not_written_into_the_clone(github):
    workspaces.create(KEY, "Clone", {**MAPPING, "github_repo": "demo/shop"}, "ada")
    folder = Path(repo.ensure(KEY)["path"])
    config = (folder / ".git" / "config").read_text(encoding="utf-8")
    assert TOKEN not in config and "symlinks = false" in config


def test_a_folder_chosen_by_a_person_is_never_touched(github, tmp_path, monkeypatch):
    monkeypatch.setenv("ONBOARDING_ROOTS", str(tmp_path))
    workspaces.create(KEY, "Clone", {**MAPPING, "github_repo": "demo/shop", "source_path": str(github.dev)}, "ada")
    (github.dev / "uncommitted.py").write_text("x = 1\n", encoding="utf-8")
    (github.dev / "app.py").write_text("my local edit\n", encoding="utf-8")
    assert repo.ensure(KEY)["managed"] is False
    assert (github.dev / "app.py").read_text(encoding="utf-8") == "my local edit\n"
    assert not (repo.root() / KEY).exists()


def test_a_repository_that_cannot_be_cloned_fails_the_sync_with_the_reason(github, monkeypatch):
    workspaces.create(KEY, "Clone", {**MAPPING, "github_repo": "demo/does-not-exist"}, "ada")
    monkeypatch.setattr(sync.time, "sleep", lambda s: None)
    out = sync.run_sync(KEY)
    assert out["status"] == "failed" and any(e.startswith("Repository:") for e in out["errors"]), out
    assert TOKEN not in str(out)
    health = {i["id"]: i for i in workspaces.health()["items"]}
    assert not health[f"code:{KEY}"]["ok"]


def test_sync_downloads_the_code_and_indexes_it(github):
    workspaces.create(KEY, "Clone", {**MAPPING, "github_repo": "demo/shop"}, "ada")
    out = sync.run_sync(KEY, full=True)
    assert out["counts"]["code_files"] == 1, out


def test_a_lead_describes_the_application_without_typing_a_folder(github, monkeypatch):
    no_mfa(monkeypatch)
    setup_admin(TestClient(app))
    lead = _client_for("lena", "lead", monkeypatch)
    workspaces.create(KEY, "Clone", {**MAPPING, "github_repo": "demo/shop"}, "ada")
    with session_scope() as s:
        s.add(WorkspaceMember(workspace_key=KEY, username="lena"))
    head = {**H, "X-QAForge-Workspace": KEY}

    early = lead.post("/api/onboarding/apps/draft", json={"app_key": KEY}, headers=head)
    assert early.status_code == 422 and "no code yet" in early.json()["detail"]
    repo.ensure(KEY)
    r = lead.post("/api/onboarding/apps/draft", json={"app_key": KEY}, headers=head)
    assert r.status_code == 200, r.text
    assert r.json()["profile"]["repo"]["local_path"] == str(wsx.source_dir(KEY))
    assert r.json()["profile"]["repo"]["url"] == "https://github.com/demo/shop"
    assert r.json()["code_downloaded"] is True                     # the screen shows the repository, not QAForge's folder
    other = lead.post("/api/onboarding/apps/draft", json={"app_key": KEY, "path": str(github.dev)}, headers=head)
    assert other.status_code == 403
