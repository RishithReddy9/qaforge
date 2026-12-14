"""Code context for the designer, non-functional cases, and CI coverage."""
from __future__ import annotations

import time

import pytest
from sqlalchemy import delete, select

from app.coverage import parse
from app.coverage import service as coverage
from app.db.models import (Approval, CaseCodeRef, CoverageReport, TeamMemory,
                           Workspace, WorkspaceMember)
from app.db.session import session_scope
from app.gate import analyzer
from app.rag import chunking
from app.workflows import engine
from app.workspaces import service as workspaces
from tests.test_auth import H, _client_for, no_mfa, on, post, setup_admin  # noqa: F401  (`on` switches sign-in on)
from tests.support.workspaces import MAPPING  # noqa: E402
from tests.test_workflows import _approve_comment  # noqa: E402

WS = "SECX"
VULNERABLE = "import subprocess\n\n\ndef run(user_input):\n    return eval(user_input)\n\n\ndef ping(host):\n    subprocess.call('ping ' + host, shell=True)\n"


def _wipe():
    with session_scope() as s:
        s.execute(delete(CoverageReport).where(CoverageReport.workspace_key.in_([WS, "PAY"])))
        s.execute(delete(Workspace).where(Workspace.key != "PAY"))      # PAY is the configured workspace every test shares
        s.execute(delete(WorkspaceMember))


@pytest.fixture(autouse=True)
def clean():
    _wipe()
    yield
    _wipe()


@pytest.fixture()
def repo_ws(tmp_path, monkeypatch):
    """A workspace whose source folder holds one deliberately unsafe file."""
    monkeypatch.setenv("ONBOARDING_ROOTS", str(tmp_path))
    (tmp_path / "app.py").write_text(VULNERABLE, encoding="utf-8")
    workspaces.create(WS, "Security test", {**MAPPING, "source_path": str(tmp_path)}, "test")
    return tmp_path


def _wait(fn, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        out = fn()
        if out:
            return out
        time.sleep(0.2)
    raise AssertionError("timed out")


def _pending(run_id):
    with session_scope() as s:
        a = s.scalar(select(Approval).where(Approval.run_id == run_id, Approval.status == "pending"))
        return (a.id, a.gate, a.payload) if a else None


# ------------------------------------------------------------------------------------------------ code as context
def test_code_is_split_by_structure_with_line_numbers_and_tags():
    src = ('LIMIT = 5\n\n@router.post("/refunds")\ndef refund(amount, user):\n    require_role(user, "agent")\n'
           '    if amount > LIMIT:\n        raise ValueError("too much")\n\nclass Store:\n    def save(self, x):\n        return x\n')
    chunks = {c.source_id: c for c in chunking.code_chunks("app/r.py", src)}
    refund = chunks["app/r.py::refund"]
    assert refund.meta["line"] == 3 and refund.meta["end_line"] == 7
    assert set(refund.meta["kinds"]) == {"route", "validation", "auth"}
    assert chunks["app/r.py::Store.save"].meta["line"] == 10
    assert "app/r.py::constants" in chunks


def test_designer_only_keeps_references_to_code_it_was_shown():
    from app.agents.design_agents import code_snippets, valid_code_refs
    hits = [{"body": "def a():\n    return 1", "meta": {"path": "app/a.py", "line": 10, "end_line": 11, "symbol": "a"}}]
    text, shown = code_snippets(hits)
    assert "app/a.py:10-11" in text and "  10 | def a():" in text
    assert valid_code_refs(["app/a.py:10", "app/a.py::a", "app/a.py:500-600", "app/invented.py:1-2", "junk ::"], shown) == ["app/a.py:10-11"]


@pytest.fixture()
def forget_answers():
    """QAForge remembers PO answers and never asks again: undo that so later tests still get their questions."""
    with session_scope() as s:
        before = set(s.scalars(select(TeamMemory.id)))
    yield
    with session_scope() as s:
        s.execute(delete(TeamMemory).where(TeamMemory.id.not_in(before)))


def test_generated_cases_store_their_code_references(forget_answers):
    run_id = engine.start("story_to_tests", "PAY", "PAY-412", {"story_key": "PAY-412"}, wait=True)
    _approve_comment(run_id)                     # the analysis comment is approved before anything else
    apr, gate, payload = _pending(run_id)
    if gate == "clarify":
        engine.resume(run_id, apr, {"status": "answered", "answers": [{"id": q["id"], "answer": "ok"} for q in payload["questions"]]}, wait=True)
    with session_scope() as s:
        refs = list(s.scalars(select(CaseCodeRef).where(CaseCodeRef.run_id == run_id)))
    assert refs and all(r.start_line >= 1 and r.path != "app/does_not_exist.py" for r in refs)


def test_non_functional_checks_follow_the_story():
    from app.agents.nfr_checks import nfr_standard_checks
    screen = {c["type"] for c in nfr_standard_checks("The agent enters a refund amount on the refund screen and clicks Submit")}
    assert screen == {"usability", "accessibility", "compatibility", "reliability", "security"}
    api_only = {c["type"] for c in nfr_standard_checks("The service recalculates the order total nightly")}
    assert "accessibility" not in api_only and "compatibility" not in api_only and "reliability" in api_only
    assert len(nfr_standard_checks("Rename a constant")) == 2          # every story gets some


def test_a_story_gets_functional_and_non_functional_cases(forget_answers):
    from app.db.models import TestCase
    run_id = engine.start("story_to_tests", "PAY", "PAY-412", {"story_key": "PAY-412"}, wait=True)
    _approve_comment(run_id)                     # the analysis comment is approved before anything else
    apr, gate, payload = _pending(run_id)
    if gate == "clarify":
        engine.resume(run_id, apr, {"status": "answered", "answers": [{"id": q["id"], "answer": "ok"} for q in payload["questions"]]}, wait=True)
    with session_scope() as s:
        techniques = {c.technique for c in s.scalars(select(TestCase).where(TestCase.run_id == run_id))}
    assert {"usability", "reliability", "security"} <= techniques          # non-functional
    assert {"boundary", "state_transition"} <= techniques                  # functional, still there


def test_non_functional_conditions_are_added_even_if_the_model_skips_them():
    from app.agents.design_agents import add_missing_conditions
    from app.agents.nfr_checks import nfr_standard_checks
    from app.agents.schemas import ConditionSet
    only_functional = ConditionSet(conditions=[{"id": "C1", "name": "Amount", "type": "input", "source": "AC-1", "risk": "high"},
                                               {"id": "C2", "name": "Roles", "type": "security", "source": "AC-2", "risk": "high"}])
    add_missing_conditions(only_functional, nfr_standard_checks("The agent submits a refund on the screen"))
    types = [c.type for c in only_functional.conditions]
    assert {"usability", "accessibility", "compatibility", "reliability"} <= set(types) and types.count("security") == 1
    assert len({c.id for c in only_functional.conditions}) == len(types)          # no clashing ids


@pytest.mark.parametrize("said,means", [("Accessibility testing", "accessibility"), ("Usability", "usability"),
                                        ("Cross browser compatibility", "compatibility"), ("resilience", "reliability")])
def test_a_model_wording_non_functional_types_loosely_is_understood(said, means):
    from app.agents.schemas import Condition
    assert Condition(id="C1", name="n", type=said, source="s", risk="low").type == means


# ------------------------------------------------------------------------------------------------ coverage
COBERTURA = ('<?xml version="1.0"?><coverage><packages><package><classes><class filename="app/a.py"><lines>'
             '<line number="1" hits="1"/><line number="2" hits="0"/><line number="3" hits="4"/><line number="4" hits="0"/>'
             '</lines></class></classes></package></packages></coverage>')
LCOV = "TN:\nSF:/home/runner/work/x/src/b.ts\nDA:1,1\nDA:2,0\nend_of_record\n"


def test_parse_cobertura_and_lcov():
    assert parse.parse("cobertura", COBERTURA) == {"app/a.py": {1: True, 2: False, 3: True, 4: False}}
    assert parse.parse("lcov", LCOV) == {"/home/runner/work/x/src/b.ts": {1: True, 2: False}}
    assert parse.match_path("/home/runner/work/x/src/b.ts", ["src/b.ts", "src/c.ts"]) == "src/b.ts"
    assert parse.match_path("a.py", ["app/a.py"]) == "app/a.py"


@pytest.mark.parametrize("fmt,text", [("cobertura", "<not xml"), ("cobertura", '<!DOCTYPE c [<!ENTITY a "aaaa">]><coverage/>'),
                                      ("cobertura", "<html/>"), ("lcov", "hello"), ("jacoco", "x")])
def test_bad_coverage_files_are_rejected(fmt, text):
    with pytest.raises(parse.CoverageError):
        parse.parse(fmt, text)


def test_coverage_is_stored_per_run_module_and_file():
    coverage.store(WS, "run-1", "abc1234def", "cobertura", parse.parse("cobertura", COBERTURA), ["app/a.py"],
                   {"modules": {"core": {"paths": ["app/"]}}})
    with session_scope() as s:
        rows = s.scalars(select(CoverageReport).where(CoverageReport.workspace_key == WS, CoverageReport.ci_run_id == "run-1"))
        assert {(r.scope, r.name, r.lines_covered, r.lines_total) for r in rows} == {
            ("run", "", 2, 4), ("module", "core", 2, 4), ("file", "app/a.py", 2, 4),
        }
    assert coverage.for_commit(WS, "abc1234def999")["files"] == {"app/a.py": (2, 4)}
    assert coverage.for_commit(WS, "ffff999") is None              # never borrow another commit's numbers


def test_gate_uses_measured_coverage_and_labels_estimates():
    facts = {"files": [{"path": "app/a.py", "added": 3, "deleted": 0, "kind": ["source"], "status": "modified"}],
             "head_sha": "abc1234", "totals": {"added": 3}, "graph": {}}
    factor = lambda ctx: next(f for f in analyzer.assess(facts, {}, ctx)["factors"] if f["id"] == "coverage")  # noqa: E731
    estimated = factor({})
    assert estimated["measured"] is False and "Estimated" in estimated["detail"]
    measured = factor({"coverage": {"run_id": "r1", "files": {"app/a.py": (2, 4)}}})
    assert measured["measured"] is True and "50%" in measured["detail"] and measured["penalty"] == 7.5
    full = factor({"coverage": {"run_id": "r1", "files": {"app/a.py": (4, 4)}}})
    assert full["penalty"] == 0


def test_ci_sync_downloads_the_coverage_artifact():
    from app.services.ops import sync_ci
    coverage._no_file.clear()
    sync_ci("PAY")
    with session_scope() as s:
        rows = list(s.scalars(select(CoverageReport).where(CoverageReport.workspace_key == "PAY")))
    assert any(r.scope == "run" and r.demo and 0 < r.lines_covered < r.lines_total for r in rows)
    assert any(r.scope == "file" and r.name == "app/refunds.py" for r in rows)
