"""G1, N4, S7: posting a Jira comment and quarantining a test now wait for a person. Both used to happen by themselves."""
import pytest

from app.governance.roles import authorize_gate
from app.mcp_client.gateway import ApprovalRequired, mcp_gateway, needs_approval
from app.workflows import engine, failure_triage, story_to_tests  # noqa: F401  (registers the workflows)
from tests.support.decide import approve_quarantine, pending


def comments(key="PAY-412"):
    return [c["body"] for c in mcp_gateway.call("api", "jira.get_issue", {"key": key})["comments"]]


@pytest.mark.parametrize("tool,args", [("jira.add_comment", {"key": "PAY-412", "body": "x"}),
                                       ("ci.quarantine_test", {"test": "t", "reason": "r"})])
def test_the_gateway_refuses_both_without_approval(tool, args):
    assert needs_approval(tool)
    with pytest.raises(ApprovalRequired):
        mcp_gateway.call("orchestrator", tool, args)
    assert not needs_approval("ci.rerun_job")            # the one write that stays automatic


@pytest.mark.parametrize("post", [False, True])
def test_the_analysis_comment_is_posted_only_when_ticked(post):
    before = comments()
    rid = engine.start("story_to_tests", "PAY", "PAY-412", {"story_key": "PAY-412"}, wait=True)
    (apr, gate, payload), = pending(rid)
    assert gate == "clarify" and payload["jira_comment"].startswith("QAForge analysis of PAY-412")
    assert comments() == before                          # nothing posted before a decision
    engine.resume(rid, apr, {"status": "answered", "answers": [], "post_comment": post}, wait=True)
    assert comments()[len(before):] == ([payload["jira_comment"]] if post else [])


def test_the_comment_goes_through_the_output_policy(monkeypatch):
    from app.safety.output_policy import OutputCheck
    monkeypatch.setattr(story_to_tests, "check_text", lambda text, source: OutputCheck("CHECKED"))
    rid = engine.start("story_to_tests", "PAY", "PAY-412", {"story_key": "PAY-412"}, wait=True)
    (_, _, payload), = pending(rid)
    assert payload["jira_comment"] == "CHECKED"


def test_the_review_summary_is_posted_only_when_ticked():
    rid = engine.start("story_to_tests", "PAY", "PAY-412", {"story_key": "PAY-412"}, wait=True)
    (apr, _, _), = pending(rid)
    engine.resume(rid, apr, {"status": "answered", "answers": []}, wait=True)
    (apr, gate, payload), = pending(rid)
    assert gate == "review"
    before = comments()
    decisions = [{"case_key": k, "decision": "approve"} for k in payload["case_keys"][:2]]
    engine.resume(rid, apr, {"status": "approved", "decisions": decisions, "post_comment": True}, wait=True)
    added = comments()[len(before):]
    assert len(added) == 1 and added[0].startswith(f"QAForge: {len(decisions)} reviewed test case"), added


def test_quarantine_waits_for_a_lead_and_shows_what_will_change():
    rid = engine.start("failure_triage", "PAY", "test_refund_history_pagination",
                       {"ci_run_id": "RUN-5521", "test": "test_refund_history_pagination"}, wait=True)
    (_, gate, payload), = pending(rid)
    assert gate == "quarantine" and payload["file"] == "quarantine.json" and payload["branch"] == "main"
    assert authorize_gate("lena", "quarantine", "lena")[0] is False          # not the person who started it
    approve_quarantine(rid)
    assert pending(rid) == []
