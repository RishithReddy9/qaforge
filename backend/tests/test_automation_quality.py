"""Making generated tests correct for any project: test contract, case routing, static checks, run-before-review with
failure sorting, the approval rule, and the automation eval harness (pass on the correct app, fail on each planted bug)."""
from __future__ import annotations

import importlib.util
import types
from pathlib import Path

import pytest

from app.testing import case_types, contract, generated_checks, preflight
from app.testing.isolated_runner import parse_pytest
from app.workflows.automation import blocking

ROOT = Path(__file__).resolve().parents[2]


def _repo(files: dict[str, str]):
    return list(files), lambda p: files.get(p, "")


APP = '''
from fastapi import FastAPI
from pydantic import BaseModel
app = FastAPI()

class ClaimIn(BaseModel):
    amount: str
    category: str
    receipt_ref: str = ""
    submit: bool = False

@app.post("/api/claims", status_code=201)
def create(body: ClaimIn):
    """Create a claim; it stays a draft unless submit is true."""

@app.get("/login", response_class=None)
def login_page():
    pass
'''
SUPPORT = '''
def as_user(name: str) -> dict:
    """Headers for a demo user."""
    return {"X-User": name}

def _private():
    pass
'''
CONFTEST = '''
import pytest

@pytest.fixture
def api():
    """In-process client, or BASE_URL when set."""

@pytest.fixture(autouse=True)
def _fast():
    yield
'''


# ------------------------------------------------------------------------------------------ 1. contract
def test_the_contract_lists_fixtures_helpers_routes_defaults_and_test_users():
    files, read = _repo({"app/main.py": APP, "tests/support.py": SUPPORT, "tests/conftest.py": CONFTEST,
                         "tests/api/test_claims.py": "def test_x(api):\n    assert api\n"})
    c = contract.build({"kind": "api", "label": "pytest", "language": "python"}, files, read,
                       {"auth": {"type": "header", "notes": "X-User header"}, "test_users": [{"name": "alex", "role": "employee"}, {"role": "no name"}]},
                       ["tests/api/test_claims.py"])
    assert c["fixtures"] == {"api": "In-process client, or BASE_URL when set."}          # _private autouse fixtures hidden
    assert c["helpers"] == [{"import": "from tests.support import as_user", "signature": "as_user(name)", "doc": "Headers for a demo user."}]
    text = contract.render(c)
    assert "POST /api/claims body=ClaimIn -> 201" in text and "submit: bool = False" in text
    assert "Test users (synthetic; use only these): alex (employee)" in text and "Sign-in: header. X-User header" in text
    assert "EXAMPLE OF AN EXISTING TEST" in text and "def test_x" in text
    assert contract.summary(c)["test_users"] == ["alex"]


def test_without_a_confirmed_profile_the_contract_says_so():
    files, read = _repo({"tests/conftest.py": CONFTEST})
    assert "No confirmed application profile" in contract.render(contract.build({"kind": "unit", "language": "python"}, files, read))


# ------------------------------------------------------------------------------------------ 3. routing
@pytest.mark.parametrize("case, expected", [
    ({"title": "Page refresh after filling the form preserves entered data"}, "browser"),
    ({"title": "Double click on Submit does not create two claims"}, "browser"),
    ({"title": "POST /api/claims returns 422 for an amount below ₹1"}, "api"),
    ({"title": "Amount 99.995 is rounded half-up to 100.00"}, "unit"),
    ({"title": "Usability: messages provide clear guidance", "technique": "usability"}, "manual"),
    ({"title": "Error text exactly matches 'Exceeds category limit'", "technique": "usability"}, "unit"),
    ({"title": "Error 'Exceeds category limit' is shown for meals above ₹2,000"}, "unit"),
])
def test_each_case_is_routed_to_the_test_type_that_can_check_it(case, expected):
    assert case_types.classify(case)[0] == expected


def test_only_fitting_cases_go_to_generation_and_the_rest_say_why():
    cases = [{"id": "C1", "title": "Page refresh keeps entered data"}, {"id": "C2", "title": "Amount is rounded half-up"},
             {"id": "C3", "title": "Visual check of the layout"}]
    keep, left = case_types.split(cases, "api")
    assert [c["id"] for c in keep] == ["C2"]
    assert {x["case_id"]: x["type"] for x in left} == {"C1": "browser", "C3": "manual"}
    assert "needs a browser test" in left[0]["reason"]
    assert [c["id"] for c in case_types.split(cases, "browser")[0]] == ["C1", "C2"]


# ------------------------------------------------------------------------------------------ 4. static checks
def test_tests_without_assertions_with_sleeps_or_hard_coded_urls_are_caught():
    code = '''
import time
import pytest

@pytest.mark.case("C1")
def test_no_assert(api):
    api.get("https://shop.vercel.app/api/claims")
    time.sleep(2)

@pytest.mark.case("C2")
def test_raises_is_fine(api):
    with pytest.raises(ValueError):
        int("x")
'''
    problems = " | ".join(generated_checks.python_problems(code, "api", {"api"}))
    assert "test_no_assert has no assertion" in problems and "Fixed waits" in problems and "https://shop.vercel.app/api/claims" in problems
    assert "test_raises_is_fine" not in problems


# ------------------------------------------------------------------------------------------ 2. run before review
OUTPUT = """
=========================== short test summary info ============================
PASSED tests/generated/test_g.py::test_rounding
FAILED tests/generated/test_g.py::test_draft - AssertionError: assert 'draft' == 'submitted'
FAILED tests/generated/test_g.py::test_limit - AssertionError: assert 201 == 422
ERROR tests/generated/test_g.py::test_remote - httpx.ConnectError: [Errno -3] Temporary failure in name resolution
"""


class ScriptedTriage:
    """Stands in for the FailureTriage agent: the limit failure contradicts the story, the draft one is the test's fault."""
    def __init__(self):
        self.seen = []

    def classify(self, evidence):
        self.seen.append(evidence)
        bug = "test_limit" in evidence["test"]
        return types.SimpleNamespace(category="product_bug" if bug else "test_data", confidence=0.8,
                                     explanation="AC-2 says 2,000 is the limit" if bug else "submit defaults to false: the claim stays a draft")


def test_failures_before_review_are_sorted_and_only_test_mistakes_block():
    triage = ScriptedTriage()
    files = {"tests/generated/test_g.py": "def test_draft(api):\n    assert False\n\ndef test_limit(api):\n    assert False\n"}
    tests = preflight.sort_failures("EXP", "EXP-2 Category limits\nAC-2: meals at most 2,000", files, parse_pytest(OUTPUT), triage)
    by = {t["name"].split("::")[-1]: t for t in tests}
    assert by["test_rounding"]["status"] == "passed" and "sorted" not in by["test_rounding"]
    assert by["test_draft"]["sorted"] == "test_mistake" and by["test_limit"]["sorted"] == "possible_bug"
    assert by["test_remote"]["sorted"] == "needs_app"                       # no model call for a network failure
    assert len(triage.seen) == 2 and "STORY" in triage.seen[0]["log_tail"] and "def test_draft" in triage.seen[0]["log_tail"]
    result = preflight.summarize({"status": "failed", "tests": tests})
    assert result["blocking"] and [t["name"].split("::")[-1] for t in preflight.mistakes(result)] == ["test_draft"]
    # once the test mistake is repaired, a test that catches a real bug no longer blocks the approval
    fixed = preflight.summarize({"status": "failed", "tests": [t for t in tests if t.get("sorted") != "test_mistake"]})
    assert not fixed["blocking"] and not blocking(fixed)
    assert blocking({"status": "failed"})                                   # an unsorted failure still blocks
    assert not blocking({"status": "not run"})


def test_api_tests_may_run_in_the_isolated_runner_but_browser_tests_wait_for_ci(monkeypatch):
    from app.testing import isolated_runner
    monkeypatch.setenv("QAFORGE_ISOLATED_TEST_IMAGE", "qaforge/test-runner:1")
    monkeypatch.setattr(isolated_runner.shutil, "which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(isolated_runner, "source_dir", lambda project: None)          # stop before staging
    out = isolated_runner.run_tests("EXP", {"kind": "browser", "framework": "pytest", "root": ""}, {})
    assert out["status"] == "not run"


def test_a_secret_in_a_test_message_is_withheld():
    fake_pat = "ghp_" + "abcdefghijklmnopqrstuvwxyz0123456789"
    out = parse_pytest(f"FAILED tests/generated/test_g.py::test_x - AssertionError: token {fake_pat} leaked\n")
    assert out[0]["message"].startswith("(message withheld")


# ------------------------------------------------------------------------------------------ 5. automation eval harness
@pytest.fixture(scope="module")
def run_evals():
    spec = importlib.util.spec_from_file_location("run_evals_mod", ROOT / "evals" / "run_evals.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GOOD_UNIT_TESTS = '''
import pytest
from app.refunds import RefundError, apply_refund, round_amount


def order(**kw):
    return {"amount": 1000.0, "refunded": 0.0, "status": "Paid", "refund_count": 0, **kw}


@pytest.mark.case("TC-1")
def test_fourth_partial_refund_is_refused():
    o = order(refund_count=3)
    with pytest.raises(RefundError, match="Maximum of 3 partial refunds"):
        apply_refund(o, "10", "support_agent")


@pytest.mark.case("TC-2")
def test_amount_rounds_half_up():
    assert str(round_amount("99.995")) == "100.00"


@pytest.mark.case("TC-3")
def test_refund_within_balance_is_accepted():
    assert apply_refund(order(), "100", "support_agent")["status"] == "Partially refunded"
'''


def test_the_eval_harness_passes_good_tests_on_the_fixed_app_and_catches_each_planted_bug(run_evals, tmp_path):
    g = run_evals.load("automation_pay412.json")
    src = ROOT / g["app_dir"]
    files = {"tests/generated/test_eval_generated.py": GOOD_UNIT_TESTS}
    fixed = run_evals._run_generated(run_evals._patched_copy(src, tmp_path / "fixed", g["fix"], set()), files)
    assert {t["status"] for t in fixed} == {"passed"} and len(fixed) == 3
    for bug, failing in (("max_partial_refunds", "test_fourth_partial_refund_is_refused"), ("rounding_half_up", "test_amount_rounds_half_up")):
        spec = next(b for b in g["bugs"] if b["id"] == bug)
        buggy = run_evals._run_generated(run_evals._patched_copy(src, tmp_path / bug, g["fix"], set(spec["keep_buggy"])), files)
        assert {t["name"].split("::")[-1] for t in buggy if t["status"] == "failed"} == {failing}
    assert not (src / "tests" / "generated" / "test_eval_generated.py").exists()      # the real sample app is never touched


def test_the_automation_eval_only_runs_where_generated_code_may_run(run_evals, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("EVAL_RUN_GENERATED", raising=False)
    assert not run_evals.may_run_generated()
    monkeypatch.setenv("CI", "true")
    assert run_evals.may_run_generated()


# ------------------------------------------------------------------------------------------ batches
def test_each_batch_gets_its_own_new_file_name():
    from app.agents.ops_agents import AutomationEngineer
    py = {"language": "python"}
    assert AutomationEngineer.file_name(py, "EXP-3_ab12cd_2") == "test_exp_3_ab12cd_2.py"
    assert AutomationEngineer.file_name({"language": "typescript"}, "EXP-3_ab12cd_1") == "exp_3_ab12cd_1.spec.ts"


def test_automation_runs_in_batches_and_one_bad_batch_does_not_break_the_others(monkeypatch):
    from app.agents.schemas import ScriptBundle
    from app.workflows import automation

    cases = [{"id": f"C{i:04d}", "title": f"case {i}", "steps": ["do"], "expected": "ok"} for i in range(1, 15)]   # 14 cases -> 3 batches
    monkeypatch.setattr(automation.library, "cases", lambda project: cases)
    monkeypatch.setattr(automation, "set_step", lambda *a, **k: None)
    calls = []

    def fake_generate(self, story, batch, datasets, target_id, file_stem=""):
        calls.append((file_stem, [c["id"] for c in batch]))
        n = len(calls)
        if n == 2:
            raise RuntimeError("model answer was cut short")
        body = "\n".join(f'@pytest.mark.case("{c["id"]}")\ndef test_{c["id"].lower()}(api):\n    assert api\n' for c in batch)
        path = f"tests/generated/test_{file_stem.lower()}.py"
        ok = n != 3
        return (ScriptBundle(files=[{"path": path, "content": "import pytest\n\n" + body}], covers_cases=[c["id"] for c in batch]),
                [{"ok": ok, "compiled": True, "issues": [] if ok else ["test_c0013 has no assertion"], "repairs": 2, "run": {"status": "not run"}}])

    monkeypatch.setattr(automation.AutomationEngineer, "generate", fake_generate)
    state = {"run_id": "run_batchtest01", "project": "EXP", "story_key": "EXP-3", "target_id": "pytest:api:",
             "case_ids": [c["id"] for c in cases], "not_automated": [{"case_id": "C0099", "title": "x", "reason": "needs a browser test"}]}
    out = automation.write_scripts(state)
    assert [len(ids) for _, ids in calls] == [6, 6, 2]                                   # every case was attempted
    assert len({stem for stem, _ in calls}) == 3 and all(stem.startswith("EXP-3_") for stem, _ in calls)
    sc = out["scripts"]
    assert sc["batches"] == 3 and [f["path"] for f in sc["files"]] == [f"tests/generated/test_{calls[0][0].lower()}.py"]
    assert sc["covers"] == [c["id"] for c in cases[:6]] and all(v["ok"] and v["batch"] == 1 for v in sc["validations"])
    reasons = {x["case_id"]: x["reason"] for x in out["not_automated"]}
    assert reasons["C0099"] == "needs a browser test"                                      # routing results are kept
    assert all("batch 2 could not be generated" in reasons[c["id"]] for c in cases[6:12])
    assert all("batch 3 still had problems after 2 repair round(s)" in reasons[c["id"]] for c in cases[12:])
    assert not automation.blocking(sc["validations"][0]["run"])                             # the good batch can be approved


def test_if_every_batch_fails_the_reviewer_still_sees_why(monkeypatch):
    from app.agents.schemas import ScriptBundle
    from app.workflows import automation
    cases = [{"id": "C0001", "title": "one"}]
    monkeypatch.setattr(automation.library, "cases", lambda project: cases)
    monkeypatch.setattr(automation, "set_step", lambda *a, **k: None)
    monkeypatch.setattr(automation.AutomationEngineer, "generate", lambda self, *a, **k: (
        ScriptBundle(files=[{"path": "tests/generated/test_x.py", "content": "def test_x():\n    pass\n"}], covers_cases=[]),
        [{"ok": False, "compiled": True, "issues": ["test_x has no assertion"], "repairs": 2, "run": {"status": "not run"}}]))
    out = automation.write_scripts({"run_id": "run_batchtest02", "project": "EXP", "story_key": "EXP-3", "target_id": "t", "case_ids": ["C0001"]})
    assert out["scripts"]["files"] and not out["scripts"]["validations"][0]["ok"]          # shown, and approval stays blocked
    assert out["not_automated"] == []
