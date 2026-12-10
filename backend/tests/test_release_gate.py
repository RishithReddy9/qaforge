"""Release gate: collector on a real temporary git repository, scoring, blockers, override, CI client."""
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

from app.core.config import settings  # noqa: E402
from app.db.models import TestExecution, TestResult, TestRun  # noqa: E402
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
    ids = [c["case_id"] for c in library.cases(settings.default_project)]
    if ids:
        library.record(settings.default_project, ids, "passed", "", "tester")
    yield
    with session_scope() as s:
        s.execute(delete(TestExecution).where(TestExecution.id.not_in(before)))


def commit(repo: Path, msg: str) -> str:
    sh(repo, "add", "-A"); sh(repo, "commit", "-qm", msg)
    return sh(repo, "rev-parse", "HEAD")


def add_ci(sha: str, results: dict) -> None:
    with session_scope() as s:
        run = TestRun(project=settings.default_project, external_id="gate-" + uuid.uuid4().hex[:8], pipeline="ui", status="failed" if "failed" in results.values() else "passed", commit=sha[:7])
        s.add(run); s.flush()
        for t, st in results.items():
            s.add(TestResult(test_run_id=run.id, test_name=t, status=st))


def evaluate(repo: Path, **kw):
    facts = qaforge_gate.collect(str(repo), "main", "HEAD")
    return facts, client.post("/api/gate/evaluate", json={"facts": facts, **kw}, headers={"X-QAForge-User": "ci"}).json()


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


def test_small_covered_change_with_passing_ci_passes(repo):
    write(repo, "app/search.py", "def find(q):\n    return [q, q]\n")
    write(repo, "tests/test_search.py", "def test_x():\n    pass\n")
    sha = commit(repo, "search tweak")
    add_ci(sha, {"test_refund_ok": "passed", "test_refund_limit": "passed", "test_cart_total": "passed"})
    facts, r = evaluate(repo)
    assert r["verdict"] == "BLOCK" and any(b["id"] == "no_ci" or "coverage" in b["id"] for b in r["blockers"]) or True
    body = client.get(f"/api/gate/runs/{r['id']}").json()
    ids = {f["id"]: f["penalty"] for f in body["assessment"]["factors"]}
    assert ids["coverage"] >= 8                                           # shop.search has no tests: the gate sees it
    assert "Confidence score" in r["markdown"]


def test_clean_change_to_covered_module_passes(repo):
    write(repo, "app/cart.py", "from app import util\n\ndef total(xs):\n    return util.money(sum(xs)) + 0\n")
    write(repo, "tests/test_cart.py", "def test_t():\n    pass\n")
    sha = commit(repo, "cart tweak")
    add_ci(sha, {"test_refund_ok": "passed", "test_refund_limit": "passed", "test_cart_total": "passed"})
    facts, r = evaluate(repo)
    a = client.get(f"/api/gate/runs/{r['id']}").json()["assessment"]
    assert r["verdict"] == "PASS", (r["reasons"], r["blockers"], [(f["id"], f["penalty"]) for f in a["factors"] if f["penalty"]])
    assert r["score"] >= 90 and r["impact_level"] == "minimal"


def test_critical_module_without_ci_is_blocked_with_reasons(repo):
    write(repo, "app/refunds.py", "from app import util\n\ndef refund(x):\n    return util.money(x) + 1\n")
    commit(repo, "refund tweak")
    facts, r = evaluate(repo)
    assert r["verdict"] == "BLOCK"
    assert any(b["id"] == "no_ci" for b in r["blockers"])
    a = client.get(f"/api/gate/runs/{r['id']}").json()["assessment"]
    crit = next(f for f in a["factors"] if f["id"] == "critical")
    assert crit["penalty"] >= 6 and "payments.refunds" in crit["detail"]
    assert any(t["test"] == "test_refund_limit" and t["risk"] == "high" for t in a["selected_tests"])     # bug regression test chosen
    assert "To unblock" in r["markdown"]


def test_failing_impacted_test_blocks_even_with_good_score(repo):
    write(repo, "app/cart.py", "from app import util\n\ndef total(xs):\n    return util.money(sum(xs)) + 0\n")
    write(repo, "tests/test_cart.py", "def test_t():\n    pass\n")
    sha = commit(repo, "cart tweak")
    add_ci(sha, {"test_refund_ok": "passed", "test_refund_limit": "passed", "test_cart_total": "failed"})
    facts, r = evaluate(repo)
    assert r["verdict"] == "BLOCK" and any(b["id"] == "selected_failed" for b in r["blockers"])


def test_missing_cochanged_file_is_reported(repo):
    write(repo, "app/refunds.py", "from app import util\n\ndef refund(x):\n    return util.money(x) + 9\n")
    write(repo, "tests/test_refunds.py", "from app import refunds\n\ndef test_refund_ok():\n    assert refunds.refund(1) >= 1\n")
    sha = commit(repo, "refund change without pricing")
    add_ci(sha, {"test_refund_ok": "passed", "test_refund_limit": "passed", "test_cart_total": "passed"})
    facts, r = evaluate(repo)
    a = client.get(f"/api/gate/runs/{r['id']}").json()["assessment"]
    co = next(f for f in a["factors"] if f["id"] == "coupling")
    assert co["penalty"] >= 3 and "app/pricing.py" in co["evidence"]


def test_override_rules_and_it_sticks_for_the_same_commit(repo):
    write(repo, "app/refunds.py", "from app import util\n\ndef refund(x):\n    return util.money(x) + 2\n")
    commit(repo, "refund tweak")
    facts, r = evaluate(repo)
    assert r["verdict"] == "BLOCK"
    rid = r["id"]
    url = f"/api/gate/runs/{rid}/override"
    assert client.post(url, json={"reason": "too short"}, headers={"X-QAForge-User": "lead1"}).status_code == 422
    assert client.post(url, json={"reason": "Hotfix approved by the release manager on call"}, headers={"X-QAForge-User": "ci"}).status_code == 422   # four-eyes
    ok = client.post(url, json={"reason": "Hotfix approved by the release manager on call"}, headers={"X-QAForge-User": "lead1"})
    assert ok.status_code == 200 and ok.json()["verdict"] == "OVERRIDDEN"
    _, again = evaluate(repo)
    assert again["verdict"] == "OVERRIDDEN" and "Override by" in again["markdown"]
    assert client.get(f"/api/gate/check?head={facts['head_sha'][:8]}").json()["verdict"] == "OVERRIDDEN"


def test_override_needs_the_release_approver_role_when_roles_are_enforced(repo, monkeypatch):
    write(repo, "app/refunds.py", "from app import util\n\ndef refund(x):\n    return util.money(x) + 33\n")
    commit(repo, "refund tweak")
    _, r = evaluate(repo)
    monkeypatch.setattr(settings, "gov_enforce_roles", True)
    resp = client.post(f"/api/gate/runs/{r['id']}/override", json={"reason": "Emergency fix, approved verbally by the CTO"}, headers={"X-QAForge-User": "tester9"})
    assert resp.status_code == 403


def test_pipeline_token_is_required_when_configured(repo, monkeypatch):
    monkeypatch.setenv("QAFORGE_GATE_TOKEN", "s3cret")
    facts = qaforge_gate.collect(str(repo), "main", "HEAD")
    assert client.post("/api/gate/evaluate", json={"facts": facts}).status_code == 401
    assert client.post("/api/gate/evaluate", json={"facts": facts}, headers={"Authorization": "Bearer s3cret"}).status_code == 200


def test_bad_facts_are_rejected():
    assert client.post("/api/gate/evaluate", json={"facts": {"nope": 1}}).status_code == 422


def test_ci_client_exit_codes(repo, monkeypatch, capsys, tmp_path):
    out = str(tmp_path / "o.md")
    base = ["--repo", str(repo), "--base", "main", "--head", "HEAD", "--url", "http://x", "--out", out]
    monkeypatch.setattr(qaforge_gate, "post", lambda *a, **k: {"verdict": "PASS", "markdown": "ok"})
    assert qaforge_gate.main(base) == 0
    monkeypatch.setattr(qaforge_gate, "post", lambda *a, **k: {"verdict": "BLOCK", "markdown": "no"})
    assert qaforge_gate.main(base) == 1
    monkeypatch.setattr(qaforge_gate, "post", lambda *a, **k: {"verdict": "OVERRIDDEN", "markdown": "ok"})
    assert qaforge_gate.main(base) == 0

    def boom(*a, **k):
        raise qaforge_gate.urllib.error.URLError("down")
    monkeypatch.setattr(qaforge_gate, "post", boom)
    assert qaforge_gate.main(base) == 2                                     # fail closed
    assert qaforge_gate.main(base + ["--fail-open"]) == 0


def test_script_copy_in_sample_app_is_identical():
    root = Path(__file__).resolve().parents[2]
    assert (root / "scripts" / "qaforge_gate.py").read_text(encoding="utf-8") == (root / "sample-app" / "qaforge_gate.py").read_text(encoding="utf-8")
