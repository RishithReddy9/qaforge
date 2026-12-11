"""R1, R2: the system card claimed rate limits that do not exist, and the cost report claimed records are deleted after 90 days."""
from app.core.config import settings
from app.reporting import detail, reports


def test_the_system_card_claims_only_what_is_there(monkeypatch):
    monkeypatch.setattr(settings, "content_safety_endpoint", "")
    card = reports.system_card_data()
    text = str(card).lower()
    assert "rate limit" not in text and "content safety" not in text            # not configured, so not claimed
    assert "names and addresses are not removed" in text
    assert "cannot catch every wording" in text
    assert {"jira.add_comment", "ci.quarantine_test"} <= set(card["human_oversight"]["approval_required_tools"])
    monkeypatch.setattr(settings, "content_safety_endpoint", "https://cs.example")
    monkeypatch.setattr(settings, "content_safety_key", "k")
    assert "Content Safety" in str(reports.system_card_data()["safeguards"])


def test_the_cost_report_does_not_claim_records_are_deleted_by_themselves(monkeypatch):
    note = detail.cost(30)["note"]
    assert "nothing is deleted by itself" in note and "Embedding" in note and "are kept for 90 days by default" not in note
    from app.governance.policy import policy
    monkeypatch.setattr(reports, "policy", lambda: {**policy(), "retention_autorun": True})
    assert "applied once a day" in detail.cost(30)["note"]


def test_agent_descriptions_do_not_claim_what_does_not_happen():
    does = {a["agent"]: a["does"] for a in reports.system_card_data()["agents"]}
    assert "sandbox" not in does["automation_engineer"] and "without running it" in does["automation_engineer"]
    assert "test cases" not in does["test_data"]               # it is not given any yet
