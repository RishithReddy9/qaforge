"""Test-only stand-in for the Azure Content Safety / Language client. No network. Lives in tests/ only.

Trigger words: ATTACK-PAYLOAD (Prompt Shields), KILL-WORDS (moderation), NOT-IN-STORY (groundedness),
COPIED-FROM-GPL (protected material); Language PII finds the names in NAMES."""
from __future__ import annotations

from app.safety.azure_guardrails import GroundednessResult, PiiEntity, ProtectedResult, ShieldResult

NAMES = {"Priya Sharma": ("Person", 0.99), "Rahul Verma": ("Person", 0.95), "Mumbai": ("Address", 0.3)}


class FakeAzure:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.sent: list[str] = []           # every string that "left" for Azure: tests check nothing secret is in it
        self.error: Exception | None = None

    def _go(self, name: str, *texts: str) -> None:
        self.calls.append(name)
        self.sent += [t for t in texts if t]
        if self.error:
            raise self.error

    def shield(self, prompt, documents):
        self._go("shield", prompt, *documents)
        return ShieldResult("ATTACK-PAYLOAD" in prompt, ["ATTACK-PAYLOAD" in d for d in documents])

    def moderate(self, text):
        self._go("moderate", text)
        return {"Hate": 0, "SelfHarm": 0, "Sexual": 0, "Violence": 6 if "KILL-WORDS" in text else 0}

    def groundedness(self, text, sources, query=None):
        self._go("groundedness", text, *sources)
        bad = "NOT-IN-STORY" in text
        return GroundednessResult(bad, 100.0 if bad else 0.0, [text] if bad else [])

    def protected_code(self, code):
        self._go("protected_code", code)
        hit = "COPIED-FROM-GPL" in code
        return ProtectedResult(hit, ["https://example.test/gpl-repo"] if hit else [])

    def pii(self, texts):
        self._go("pii", *texts)
        return [[PiiEntity(n, cat, conf) for n, (cat, conf) in NAMES.items() if n in t] for t in texts]
