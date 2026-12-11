"""N10: each story reads the code of its own pull request or branch, without moving the shared checkout or running it."""
import subprocess
import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.agents.design_agents import RequirementsAnalyst
from app.db.models import CaseReview, Requirement, StoryCode, TestCase
from app.db.session import session_scope
from app.main import app
from app.services import story_code
from app.workspaces import context
from tests.support import workspace

WS = {"X-QAForge-Workspace": "LIB"}


def git(repo, *args):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=T", "-c", "commit.gpgsign=false", *args],
                          cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def branch(repo, name, path, content):
    git(repo, "checkout", "-q", "-b", name, "main")
    (repo / path).parent.mkdir(parents=True, exist_ok=True)
    (repo / path).write_text(content, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", name)
    git(repo, "checkout", "-q", "main")


@pytest.fixture()
def repo(library_ws):
    r = library_ws
    git(r, "init", "-q", "-b", "main")
    (r / "app").mkdir()
    (r / "app" / "loans.py").write_text("LOAN_DAYS = 14\n", encoding="utf-8")
    git(r, "add", "-A")
    git(r, "commit", "-qm", "first")
    branch(r, "feature/LIB-1-renewals", "app/renew.py", "def renew_loan(loan):\n    return 'RENEWAL-CODE'\n")
    branch(r, "LIB-2-holds", "app/holds.py", "def place_hold(book):\n    return 'HOLD-CODE'\n")
    branch(r, "feature/LIB-11-other", "app/other.py", "X = 1\n")
    workspace.ensure("LIB", source_path=str(r))
    with session_scope() as s:
        for key, title in (("LIB-1", "Renew a loan"), ("LIB-2", "Place a hold"), ("LIB-3", "Nothing yet")):
            s.add(Requirement(project="LIB", external_id=key, title=title))
    yield r
    with session_scope() as s:
        for model, col in ((StoryCode, StoryCode.project), (Requirement, Requirement.project), (TestCase, TestCase.project), (CaseReview, CaseReview.project)):
            s.execute(delete(model).where(col == "LIB"))


def found(key):
    return story_code.find("LIB", key)[0]


def test_changes_are_found_by_the_story_key_only(repo):
    assert [c["ref"] for c in found("LIB-1")] == ["feature/LIB-1-renewals"]            # not LIB-11
    assert [c["ref"] for c in found("LIB-2")] == ["LIB-2-holds"]
    assert found("LIB-3") == []


def test_two_stories_at_the_same_time_each_read_their_own_code(repo):
    for key in ("LIB-1", "LIB-2"):
        story_code.choose("LIB", key, found(key)[0]["commit"], "tina")
    head = git(repo, "rev-parse", "HEAD"), git(repo, "branch", "--show-current")
    out = {}

    def read(key):
        with context.use("LIB"):
            out[key] = story_code.read("LIB", key)

    threads = [threading.Thread(target=read, args=(k,)) for k in ("LIB-1", "LIB-2") for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    one, two = (str(story_code.hits(out[k], "renew hold loan book")) for k in ("LIB-1", "LIB-2"))
    assert "RENEWAL-CODE" in one and "HOLD-CODE" not in one
    assert "HOLD-CODE" in two and "RENEWAL-CODE" not in two
    assert "branch feature/LIB-1-renewals at " in out["LIB-1"]["label"]
    assert (git(repo, "rev-parse", "HEAD"), git(repo, "branch", "--show-current")) == head       # never switched
    assert not (repo / "app" / "renew.py").exists()


def test_the_analysis_uses_the_new_code_and_names_it():
    ctx = RequirementsAnalyst("PAY").gather_context("PAY-412")
    assert ctx["new_code"]["ref"] == "feature/PAY-412-partial-refunds"
    assert any(h["title"].startswith("[new in feature/PAY-412") for h in ctx["code"])
    assert RequirementsAnalyst("PAY").analyse(ctx).mismatches


def test_without_new_code_no_mismatch_is_reported():
    analyst = RequirementsAnalyst("PAY")
    ctx = analyst.gather_context("PAY-412")
    ctx["new_code"] = None
    assert analyst.analyse(ctx).mismatches == []


def test_new_commits_on_the_chosen_change_flag_the_test_cases(repo):
    story_code.choose("LIB", "LIB-1", found("LIB-1")[0]["commit"], "tina")
    with session_scope() as s:
        req = s.query(Requirement).filter_by(external_id="LIB-1").one().id
        s.add(TestCase(project="LIB", case_key="TC-R", external_id="C88001", requirement_id=req, title="Renew", status="published"))
    assert story_code.check_for_updates("LIB") == []
    git(repo, "checkout", "-q", "feature/LIB-1-renewals")
    (repo / "app" / "renew.py").write_text("def renew_loan(loan):\n    return 'CHANGED'\n", encoding="utf-8")
    git(repo, "commit", "-qam", "more")
    git(repo, "checkout", "-q", "main")
    assert story_code.check_for_updates("LIB") == ["LIB-1"]
    from app.testing import library
    assert library.cases("LIB")[0]["needs_review"].startswith("The code changed")
    assert story_code.check_for_updates("LIB") == []                  # once


def test_the_tester_picks_on_the_web_and_only_from_what_was_found(repo):
    web = TestClient(app)
    r = web.get("/api/stories/LIB-1/code", headers=WS).json()
    assert r["chosen"] is None and r["status"] == story_code.NOT_AVAILABLE and len(r["changes"]) == 1
    assert web.put("/api/stories/LIB-1/code", json={"commit": "deadbeef"}, headers=WS).status_code == 404
    r = web.put("/api/stories/LIB-1/code", json={"commit": r["changes"][0]["commit"]}, headers=WS).json()
    assert r["chosen"]["ref"] == "feature/LIB-1-renewals" and r["status"].startswith("Using branch")
    r = web.put("/api/stories/LIB-1/code", json={"commit": ""}, headers=WS).json()
    assert r["chosen"]["kind"] == "none" and r["status"] == story_code.NOT_AVAILABLE


def test_pull_requests_are_found_and_read_through_github(monkeypatch):
    import base64
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mcp-servers"))
    import code_local

    class Api:
        def __init__(self, *a, **k):
            pass

        def request(self, method, path, **kw):
            assert method == "GET"
            if path.endswith("/pulls"):
                return [{"number": 7, "title": "LIB-1: renewals", "html_url": "u", "head": {"ref": "renewals", "sha": "a" * 40}, "base": {"ref": "main"}},
                        {"number": 8, "title": "LIB-10 something", "html_url": "u", "head": {"ref": "x", "sha": "b" * 40}, "base": {"ref": "main"}}]
            if path.endswith("/branches"):
                return [{"name": "renewals", "commit": {"sha": "a" * 40}}, {"name": "spike/LIB-1", "commit": {"sha": "c" * 40}}]
            if "/compare/" in path:
                return {"files": [{"filename": "app/renew.py", "status": "added", "patch": "+x"}, {"filename": "gone.py", "status": "removed"}]}
            return {"content": base64.b64encode(b"def renew():\n    pass\n").decode()}

    monkeypatch.setattr(code_local, "Api", Api)
    monkeypatch.setenv("GITHUB_ACTIONS_TOKEN", "t")
    monkeypatch.setattr(code_local, "ws_value", lambda name, env, default="": {"github_repo": "acme/lib", "github_branch": "main"}.get(name, default))
    changes = code_local.code_find_story_changes("LIB-1")["changes"]
    assert [(c["kind"], c["ref"], c["number"]) for c in changes] == [("pr", "renewals", 7), ("branch", "spike/LIB-1", 0)]
    files = code_local.code_read_change("a" * 40)["files"]
    assert [(f["path"], bool(f["content"])) for f in files] == [("app/renew.py", True), ("gone.py", False)]
    assert code_local.code_read_change("--output=x")["error"]
