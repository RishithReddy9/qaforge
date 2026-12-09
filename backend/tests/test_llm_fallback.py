"""A 403/401/404 from one provider falls through to the next model; a 400 still stops the chain."""
import httpx
import openai
import pytest

from app.llm import gateway as gw
from app.llm.gateway import LLMError, LLMResult


def _err(cls, status):
    req = httpx.Request("POST", "http://x")
    return cls("nope", response=httpx.Response(status, request=req), body=None)


@pytest.fixture()
def chain(monkeypatch):
    monkeypatch.setattr(gw, "tier_chain", lambda tier: ["genailab/m1", "azure/m2", "mock/m3"])
    monkeypatch.setattr(gw, "get_provider", lambda name: type("P", (), {"configured": True})())
    monkeypatch.setattr(type(gw.settings), "is_mock_llm", property(lambda self: False))
    monkeypatch.setattr(gw.settings, "allow_external_fallback", True)
    monkeypatch.setattr(gw.settings, "llm_cache_enabled", False)


def run(monkeypatch, errors):
    calls = []

    def fake(self, ref, *a, **k):
        calls.append(ref)
        if ref in errors:
            raise errors[ref]
        return LLMResult("ok", None, "x", ref, 1, 1, 1, 0.0)
    monkeypatch.setattr(gw.LLMGateway, "_call", fake)
    return calls


def test_403_on_primary_falls_back(chain, monkeypatch):
    calls = run(monkeypatch, {"genailab/m1": _err(openai.PermissionDeniedError, 403)})
    r = gw.gateway.complete(tier="fast", messages=[{"role": "user", "content": "hi"}], agent="t")
    assert calls == ["genailab/m1", "azure/m2"] and r.fallback_used


def test_400_on_primary_still_stops(chain, monkeypatch):
    calls = run(monkeypatch, {"genailab/m1": _err(openai.BadRequestError, 400)})
    with pytest.raises(LLMError, match="non-retriable"):
        gw.gateway.complete(tier="fast", messages=[{"role": "user", "content": "hi"}], agent="t")
    assert calls == ["genailab/m1"]


def test_all_failing_message_says_why(chain, monkeypatch):
    run(monkeypatch, {r: _err(openai.PermissionDeniedError, 403) for r in ("genailab/m1", "azure/m2", "mock/m3")})
    with pytest.raises(LLMError) as e:
        gw.gateway.complete(tier="fast", messages=[{"role": "user", "content": "hi"}], agent="t")
    assert "genailab/m1" in str(e.value) and "azure/m2" in str(e.value)
