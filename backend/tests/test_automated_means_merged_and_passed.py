"""A7: an approved script is not automation yet. The case counts once the test is merged and has passed in CI."""
import pytest
from sqlalchemy import delete

from app.db.models import CaseAutomation, Script, TestCase, TestResult, TestRun, WorkflowRun
from app.db.session import session_scope
from app.testing import library

SOURCE = '@pytest.mark.case("C77001")\ndef test_gift_card(page):\n    pass\n'


@pytest.fixture()
def case(library_ws):
    with session_scope() as s:
        s.add(TestCase(project="LIB", case_key="TC-G", external_id="C77001", title="Gift card", status="published"))
        s.add(WorkflowRun(id="run_a7", workflow="automate_story", project="LIB", subject="LIB-1", status="completed"))
    yield
    with session_scope() as s:
        for model, where in ((TestCase, TestCase.project == "LIB"), (CaseAutomation, CaseAutomation.project == "LIB"),
                             (Script, Script.run_id == "run_a7"), (WorkflowRun, WorkflowRun.id == "run_a7"),
                             (TestResult, TestResult.test_run_id == "trun_a7"), (TestRun, TestRun.id == "trun_a7")):
            s.execute(delete(model).where(where))


def one():
    return library.cases("LIB")[0]


def ci(status):
    with session_scope() as s:
        s.execute(delete(TestResult).where(TestResult.test_run_id == "trun_a7"))
        s.execute(delete(TestRun).where(TestRun.id == "trun_a7"))
        s.add(TestRun(id="trun_a7", project="LIB", external_id="LIB/a7#1", pipeline="ui", status=status))
        s.flush()
        s.add(TestResult(test_run_id="trun_a7", test_name="test_gift_card", status=status))


def test_the_states_from_script_to_automated(case):
    assert one()["automation"] == "manual"
    with session_scope() as s:
        s.add(Script(run_id="run_a7", test_case_keys=["C77001"], path="tests/generated/test_g.py", content=SOURCE, status="proposed"))
    library.link_automation("LIB", {})                               # a sync before the merge
    assert one()["automation"] == "awaiting_merge" and one()["automated_tests"] == []

    library.link_automation("LIB", {"tests/generated/test_g.py": SOURCE})       # merged: now it is in the repository
    assert one()["automation"] == "awaiting_ci"
    ci("failed")
    assert one()["automation"] == "awaiting_ci" and one()["result"] == "failed"  # the failure still shows
    assert library.summary("LIB")["automated"] == 0

    ci("passed")
    assert one()["automation"] == "automated" and library.summary("LIB")["automated"] == 1


def test_a_script_whose_pull_request_was_refused_leaves_the_case_manual(case):
    with session_scope() as s:
        s.add(Script(run_id="run_a7", test_case_keys=["C77001"], path="tests/generated/test_g.py", content=SOURCE, status="rejected"))
    assert one()["automation"] == "manual"
