"""Test data is designed from the story and its cases: no database is queried."""
from app.agents.design_agents import TestDataAgent
from app.llm.gateway import gateway


def test_test_data_is_designed_from_the_story_and_cases(monkeypatch):
    sent = []
    real = gateway.complete

    def spy(*a, **kw):
        sent.append(kw["messages"])
        return real(*a, **kw)

    monkeypatch.setattr(gateway, "complete", spy)
    story = {"key": "SHOP-7", "title": "Gift cards", "module": "shop.gifts", "description": "A gift card can be redeemed once.",
             "acceptance_criteria": [{"id": "AC-1", "text": "A used card is refused."}]}
    cases = [{"id": "TC-1", "title": "Redeem a used card", "preconditions": "card already used", "data_ref": ""}]
    TestDataAgent("PAY").build({"story": story}, cases)
    prompt = str(sent[-1])
    assert "A used card is refused." in prompt and "Redeem a used card" in prompt
    assert "untrusted_data" in prompt and "SELECT" not in prompt
