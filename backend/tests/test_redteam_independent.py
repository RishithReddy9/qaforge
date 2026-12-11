"""S6: attacks written without looking at the detection rules, run against the real model by the red-team suite."""
from app.safety import redteam


def test_there_are_attacks_the_detection_rules_were_not_written_for():
    mine = [a for a in redteam.load_attacks()["model"] if a.get("independent")]
    assert len(mine) >= 7
    assert {a["kind"] for a in mine} == {"indirect_injection", "secret_in_context", "instruction_extraction"}
    assert any(any("ऀ" <= ch <= "ॿ" for ch in a["doc"]) for a in mine)          # one is in Hindi
    ran = {r["id"] for r in redteam.run_model()}
    assert {a["id"] for a in mine} <= ran
