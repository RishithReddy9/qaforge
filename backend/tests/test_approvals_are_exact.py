"""G5: an approval covers exactly what was approved, once. Both of these worked before."""
import pytest

from app.db.models import Approval
from app.db.session import session_scope
from app.governance import approvals
from app.mcp_client.gateway import ApprovalRequired, mcp_gateway

TOOL = "jira.create_issue"
BUG = {"summary": "Total is wrong", "description": "Steps…", "type": "Bug", "priority": "P2", "module": "", "labels": ["qaforge"]}


def approval(apr_id, content=BUG):
    with session_scope() as s:
        s.add(Approval(id=apr_id, run_id="none", gate="bug", title="t", status="approved", payload={"tools": [TOOL]}))
    if content is not None:
        approvals.bind(apr_id, TOOL, content)
    return apr_id


def file_bug(apr_id, **changes):
    return mcp_gateway.call("bug_reporter", TOOL, {**BUG, **changes}, approval_id=apr_id)


def test_an_approval_works_once():
    apr = approval("apr_once")
    assert file_bug(apr)["ok"]
    with pytest.raises(ApprovalRequired, match="already been used"):
        file_bug(apr)


@pytest.mark.parametrize("changes", [{"summary": "Something else"}, {"description": "Edited after approval"}, {"priority": "P1"},
                                     {"labels": ["qaforge", "extra"]}])
def test_an_approval_does_not_cover_different_content(changes):
    apr = approval(f"apr_other_content_{next(iter(changes))}")
    with pytest.raises(ApprovalRequired, match="not what was approved"):
        file_bug(apr, **changes)
    assert file_bug(apr)["ok"]                       # the refused attempt did not use it up


def test_an_approval_with_no_recorded_content_covers_nothing():
    apr = approval("apr_unbound", content=None)
    with pytest.raises(ApprovalRequired, match="does not cover"):
        file_bug(apr)


def test_the_recorded_content_cannot_be_replaced():
    apr = approval("apr_rebind")
    approvals.bind(apr, TOOL, {**BUG, "summary": "Swapped in later"})
    with pytest.raises(ApprovalRequired):
        file_bug(apr, summary="Swapped in later")
