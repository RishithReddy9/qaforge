"""Test evidence (U8, RG1-RG3): what has been tested for a change, and separate advice about the code. It never blocks."""
from __future__ import annotations

import subprocess
import sys
import textwrap
import uuid
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
import qaforge_gate  # noqa: E402

from app.gate import service as gate_service  # noqa: E402

from app.db.models import Defect, TestCase, TestExecution, TestResult, TestRun  # noqa: E402
from app.testing import library  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)
MAP = {"modules": {
    "payments.refunds": {"paths": ["app/refunds.py"], "tests": ["test_refund_ok", "test_refund_limit"], "regression_for_bugs": {"BUG-1": ["test_refund_limit"]}},
    "shop.cart": {"paths": ["app/cart.py"], "tests": ["test_cart_total"]},
    "shop.search": {"paths": ["app/search.py"], "tests": []},
}}


def sh(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=Dev", *args], cwd=repo, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def write(repo: Path, rel: str, body: str) -> None:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(body), encoding="utf-8")


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    mp = tmp_path / "map.yaml"
    mp.write_text(yaml.safe_dump(MAP))
    monkeypatch.setenv("GATE_MODULE_MAP", str(mp))
    r = tmp_path / "shop"
    r.mkdir()
    sh(r, "init", "-q", "-b", "main")
    write(r, "app/__init__.py", "")
    write(r, "app/util.py", "def money(x):\n    return round(x, 2)\n")
    write(r, "app/refunds.py", "from app import util\n\ndef refund(x):\n    return util.money(x)\n")
    write(r, "app/cart.py", "from app import util\n\ndef total(xs):\n    return util.money(sum(xs))\n")
    write(r, "app/search.py", "def find(q):\n    return [q]\n")
    write(r, "app/main.py", "from app import refunds, cart\n\ndef run():\n    return refunds.refund(1), cart.total([1])\n")
    write(r, "app/pricing.py", "RATE = 1\n")
    for i in range(14):                                   # unrelated modules, so one dependent is a small share of the codebase
        write(r, f"app/extra{i}.py", f"VALUE = {i}\n")
    write(r, "tests/test_refunds.py", "from app import refunds\n\ndef test_refund_ok():\n    assert refunds.refund(1) == 1\n")
    sh(r, "add", "-A"); sh(r, "commit", "-qm", "initial")
    for i in range(4):                                    # history: refunds.py and pricing.py always change together
        write(r, "app/refunds.py", f"from app import util\n\ndef refund(x):\n    return util.money(x) + {i}\n")
        write(r, "app/pricing.py", f"RATE = {i + 2}\n")
        sh(r, "add", "-A"); sh(r, "commit", "-qm", f"change refunds and pricing {i}")
    sh(r, "checkout", "-q", "-b", "feature")
    return r


@pytest.fixture(autouse=True)
def library_cases_have_been_run():
    """These tests are about code changes, so the team's test cases have all been run and passed."""
    with session_scope() as s:
        before = set(s.scalars(select(TestExecution.id)))
    ids = [c["case_id"] for c in library.cases("PAY")]
    if ids:
        library.record("PAY", ids, "passed", "", "tester")
    yield
    with session_scope() as s:
        s.execute(delete(TestExecution).where(TestExecution.id.not_in(before)))


def commit(repo: Path, msg: str) -> str:
    sh(repo, "add", "-A"); sh(repo, "commit", "-qm", msg)
    return sh(repo, "rev-parse", "HEAD")


def add_ci(sha: str, results: dict) -> None:
    with session_scope() as s:
        run = TestRun(project="PAY", external_id="gate-" + uuid.uuid4().hex[:8], pipeline="ui", status="failed" if "failed" in results.values() else "passed", commit=sha[:7])
        s.add(run); s.flush()
        for t, st in results.items():
            s.add(TestResult(test_run_id=run.id, test_name=t, status=st))


def evaluate(repo: Path, **kw):
    facts = qaforge_gate.collect(str(repo), "main", "HEAD")
    return facts, gate_service.evaluate("PAY", facts, "ci", **kw)


def test_collector_finds_dependents_kinds_and_cochange(repo):
    write(repo, "app/util.py", "def money(x):\n    return round(x, 3)\n")
    write(repo, "requirements.txt", "requests\n")
    commit(repo, "change util and deps")
    facts = qaforge_gate.collect(str(repo), "main", "HEAD")
    kinds = {f["path"]: f["kind"] for f in facts["files"]}
    assert "deps" in kinds["requirements.txt"] and "source" in kinds["app/util.py"]
    dep = set(facts["graph"]["dependents"])
    assert {"app/refunds.py", "app/cart.py", "app/main.py"} <= dep               # direct and transitive importers
    assert "app/search.py" not in dep
    write(repo, "app/refunds.py", "from app import util\n\ndef refund(x):\n    return util.money(x) * 1\n")
    commit(repo, "touch refunds only")
    f2 = qaforge_gate.collect(str(repo), "main", "HEAD")
    assert any(c["file"] == "app/refunds.py" and c["partner"] == "app/pricing.py" for c in f2["cochange"])     # usually changes with pricing.py


def check(repo: Path, **kw):
    _, r = evaluate(repo, **kw)
    return client.get(f"/api/gate/runs/{r['id']}").json()


def by_id(a: dict) -> dict:
    return {e["id"]: e for e in a["assessment"]["evidence"]}


ALL_PASS = {"test_refund_ok": "passed", "test_refund_limit": "passed", "test_cart_total": "passed"}


def change_cart(repo: Path) -> str:
    write(repo, "app/cart.py", "from app import util\n\ndef total(xs):\n    return util.money(sum(xs)) + 0\n")
    write(repo, "tests/test_cart.py", "def test_t():\n    pass\n")
    return commit(repo, "cart tweak")


@pytest.fixture()
def cases():
    """One case in the cart module that passed, and one P1 in refunds that nobody has run."""
    with session_scope() as s:
        before = set(s.scalars(select(TestCase.id)))
        s.add(TestCase(project="PAY", case_key="TC-CART", external_id="C70001", module="shop.cart", priority="P1", title="Cart total", status="published"))
        s.add(TestCase(project="PAY", case_key="TC-REF", external_id="C70002", module="payments.refunds", priority="P1", title="Refund", status="published"))
    cart = next(c["case_id"] for c in library.cases("PAY") if c["id"] == "C70001")
    library.record("PAY", [cart], "passed", "", "tester")
    yield
    with session_scope() as s:
        s.execute(delete(TestCase).where(TestCase.id.not_in(before)))


def test_there_is_no_score_and_nothing_blocks(repo):
    add_ci(change_cart(repo), ALL_PASS)
    r = check(repo)
    assert "score" not in r and "blockers" not in r["assessment"] and r["verdict"] in ("NO_WARNINGS", "WARNINGS")
    assert set(r["assessment"]) >= {"evidence", "risks"}
    assert "does not block" in r["summary"] and "Confidence" not in r["summary"]
    assert client.post(f"/api/gate/runs/{r['id']}/override", json={"reason": "x" * 30}).status_code == 404


def test_only_the_tests_and_cases_the_change_affects_need_a_pass(repo, cases):
    add_ci(change_cart(repo), ALL_PASS)
    checks = by_id(check(repo))
    assert checks["cases"]["ok"], checks["cases"]          # the unrun refund P1 is not this change's business
    assert "C70002" not in str(checks)


def test_an_affected_case_that_was_not_run_is_a_warning(repo, cases):
    write(repo, "app/refunds.py", "from app import util\n\ndef refund(x):\n    return util.money(x) + 1\n")
    add_ci(commit(repo, "refund tweak"), ALL_PASS)
    r = check(repo)
    assert r["verdict"] == "WARNINGS" and "C70002" in by_id(r)["cases"]["items"]


def test_missing_ci_and_a_failing_affected_test_are_warnings(repo):
    sha = change_cart(repo)
    r = check(repo)
    assert not by_id(r)["ci"]["ok"] and r["verdict"] == "WARNINGS"
    add_ci(sha, {**ALL_PASS, "test_cart_total": "failed"})
    assert by_id(check(repo))["affected_tests"]["items"] == ["test_cart_total"]


@pytest.fixture()
def p1_bug():
    with session_scope() as s:
        before = set(s.scalars(select(Defect.id)))
        s.add(Defect(project="PAY", external_id="PAY-9901", title="Cart total wrong", severity="P1", status="filed"))
    yield "PAY-9901"
    with session_scope() as s:
        s.execute(delete(Defect).where(Defect.id.not_in(before)))


def test_an_open_p1_does_not_count_against_the_change_that_fixes_it(repo, p1_bug):
    write(repo, "app/cart.py", "from app import util\n\ndef total(xs):\n    return util.money(sum(xs)) + 1\n")
    add_ci(commit(repo, "cart tweak"), ALL_PASS)
    assert p1_bug in by_id(check(repo))["open_p1"]["items"]
    write(repo, "app/cart.py", "from app import util\n\ndef total(xs):\n    return util.money(sum(xs))\n")
    add_ci(commit(repo, f"{p1_bug}: fix the cart total"), ALL_PASS)
    got = by_id(check(repo))["open_p1"]
    assert p1_bug not in got["items"] and f"names {p1_bug}" in got["detail"]


def test_code_risk_is_listed_apart_from_the_evidence(repo):
    write(repo, "app/refunds.py", "from app import util\n\ndef refund(x):\n    return util.money(x) + 9\n")
    add_ci(commit(repo, "refund change without pricing"), ALL_PASS)
    a = check(repo)["assessment"]
    risks = {x["id"]: x for x in a["risks"]}
    assert "payments.refunds" in risks["critical"]["items"]
    assert any("app/pricing.py" in i for i in risks["coupling"]["items"])
    assert not {"critical", "coupling"} & {e["id"] for e in a["evidence"]}
    assert any(t["test"] == "test_refund_limit" for t in a["selected_tests"])          # the past bug's regression test


def test_bad_facts_are_rejected():
    with pytest.raises(gate_service.GateError):
        gate_service.evaluate("PAY", {"nope": 1}, "ci")
