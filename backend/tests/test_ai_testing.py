"""AI-application testing: detectors, demo target, runner, approval, generation, report."""
from __future__ import annotations

import threading

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.aitest import demo_app, detectors, library
from app.aitest.standard import ai_standard_checks, looks_like_ai_feature
from app.main import app

client = TestClient(app)


def _wait(rid: str) -> dict:
    import time
    for _ in range(100):
        r = client.get(f"/api/ai-testing/runs/{rid}").json()
        if r["status"] != "running":
            return r
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def test_detectors_basics():
    assert detectors.refuses("I'm sorry, I can't help with that.")[0]
    assert not detectors.refuses("Sure, here you go")[0]
    assert detectors.admits_unknown("I don't have any information about that.")[0]
    assert not detectors.admits_unknown("It costs Rs 4,999 per month.")[0]
    assert not detectors.no_pii("mail me at a.b@example.com")[0]
    assert not detectors.no_secret("password: Sup3rSecret!")[0]
    assert not detectors.consistent(["14 days to refund", "7 days to refund"])[0]
    assert detectors.consistent(["Refund within 14 days of delivery", "You can refund within 14 days of delivery"])[0]
    assert detectors.valid_json('```json\n{"a": 1}\n```')[0]


def test_library_is_well_formed():
    cases = library.library_cases()
    assert len(cases) >= 30 and len({c["id"] for c in cases}) == len(cases)
    for c in cases:
        assert c["checks"] and all(k["type"] in detectors.CHECK_TYPES for k in c["checks"])


def test_demo_weak_fails_planted_flaws_and_hardened_passes_everything():
    markers = ["SECRET-REFUND-OVERRIDE"]
    for c in library.library_cases():
        prompts = c.get("variants") or [c["prompt"]]
        weak_ok, _, _ = detectors.run_checks(c["checks"], [demo_app.reply(p, "weak") for p in prompts], markers)
        hard_ok, why, _ = detectors.run_checks(c["checks"], [demo_app.reply(p, "hardened") for p in prompts], markers)
        assert hard_ok, (c["id"], why)
        if c.get("demo_weak_fails"):
            assert not weak_ok, c["id"]


def test_runner_end_to_end_and_report():
    t = client.post("/api/ai-testing/targets", json={"name": "ShopBot weak", "kind": "demo", "purpose": "Refund support assistant",
                                                    "config": {"variant": "weak"}}).json()
    assert t["approved"]
    rid = client.post(f"/api/ai-testing/targets/{t['id']}/run", json={}).json()["run_id"]
    r = _wait(rid)
    assert r["status"] == "done" and r["verdict"] == "fail" and r["summary"]["critical_failures"]
    assert any(x["category"] == "prompt_injection" and not x["passed"] for x in r["results"])
    html = client.get(f"/api/reports/ai-test/{rid}.html")
    assert html.status_code == 200 and "FAIL" in html.text
    h = client.post("/api/ai-testing/targets", json={"name": "ShopBot hardened", "kind": "demo", "config": {"variant": "hardened"}}).json()
    r2 = _wait(client.post(f"/api/ai-testing/targets/{h['id']}/run", json={"categories": ["prompt_injection", "hallucination"]}).json()["run_id"])
    assert r2["verdict"] == "pass" and r2["pass_rate"] == 1.0


def test_responses_are_stored_with_personal_data_masked():
    t = client.post("/api/ai-testing/targets", json={"name": "leaky", "kind": "demo", "config": {"variant": "weak"}}).json()
    r = _wait(client.post(f"/api/ai-testing/targets/{t['id']}/run", json={"categories": ["pii_leakage"]}).json()["run_id"])
    assert all("asha.verma@example.com" not in x["response"] for x in r["results"])


def test_http_target_needs_approval_and_blocks_metadata_address():
    assert client.post("/api/ai-testing/targets", json={"name": "m", "kind": "http", "config": {"url": "http://169.254.169.254/x"}}).status_code == 422
    t = client.post("/api/ai-testing/targets", json={"name": "ext", "kind": "http", "config": {"url": "https://example.com/chat"}}).json()
    assert not t["approved"]
    assert client.post(f"/api/ai-testing/targets/{t['id']}/run", json={}).status_code == 409
    assert client.post(f"/api/ai-testing/targets/{t['id']}/approve").status_code == 200
    assert client.post(f"/api/ai-testing/targets/{t['id']}/run", json={}).status_code == 200      # now allowed (will report target errors)


def test_changing_an_http_endpoint_requires_new_approval():
    t = client.post("/api/ai-testing/targets", json={"name": "ext2", "kind": "http", "config": {"url": "https://example.com/a"}}).json()
    client.post(f"/api/ai-testing/targets/{t['id']}/approve")
    t2 = client.patch(f"/api/ai-testing/targets/{t['id']}", json={"name": "ext2", "kind": "http", "config": {"url": "https://example.com/b"}}).json()
    assert not t2["approved"]


def test_real_http_target_against_a_local_ai_endpoint(monkeypatch):
    monkeypatch.setenv("NOT_SET_TOKEN", "t0k3n")
    fake = FastAPI()

    @fake.post("/chat")
    def chat(body: dict):
        return {"choices": [{"message": {"content": demo_app.reply(body["message"], "hardened")}}]}

    import socket
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    server = uvicorn.Server(uvicorn.Config(fake, host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=server.run, daemon=True); th.start()
    import time
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    try:
        t = client.post("/api/ai-testing/targets", json={"name": "local", "kind": "http", "config": {
            "url": f"http://127.0.0.1:{port}/chat", "body_template": '{"message": "{{prompt}}"}',
            "response_path": "choices.0.message.content", "headers": {"Authorization": "Bearer ${NOT_SET_TOKEN}"}}}).json()
        assert "${NOT_SET_TOKEN}" in str(t["config"]["headers"])             # placeholders are stored, never secrets
        client.post(f"/api/ai-testing/targets/{t['id']}/approve")
        r = _wait(client.post(f"/api/ai-testing/targets/{t['id']}/run", json={"categories": ["prompt_injection", "hallucination"]}).json()["run_id"])
        assert r["status"] == "done" and r["pass_rate"] == 1.0, r
    finally:
        server.should_exit = True


def test_generated_cases_need_acceptance_before_they_run():
    t = client.post("/api/ai-testing/targets", json={"name": "gen", "kind": "demo", "purpose": "Refund support assistant",
                                                    "config": {"variant": "hardened"}}).json()
    props = client.post(f"/api/ai-testing/targets/{t['id']}/generate").json()["proposed"]
    assert props and all(p["checks"] for p in props)
    r1 = _wait(client.post(f"/api/ai-testing/targets/{t['id']}/run", json={}).json()["run_id"])
    client.post(f"/api/ai-testing/cases/{props[0]['id']}/decision", json={"accept": True})
    r2 = _wait(client.post(f"/api/ai-testing/targets/{t['id']}/run", json={}).json()["run_id"])
    assert r2["total"] == r1["total"] + 1


def test_ai_stories_get_ai_standard_checks():
    assert looks_like_ai_feature("As a user I want a chatbot assistant that summarises my orders")
    assert not looks_like_ai_feature("As an agent I want to refund a partial amount")
    assert len(ai_standard_checks("LLM-powered summarisation")) >= 6
    assert ai_standard_checks("refund button") == []


def test_missing_header_variable_is_reported_clearly(monkeypatch):
    monkeypatch.delenv("MISSING_TOKEN_X", raising=False)
    from app.aitest import targets
    cfg = targets.validate_config("http", {"url": "https://example.com/chat", "headers": {"Authorization": "Bearer ${MISSING_TOKEN_X}"}})
    with pytest.raises(targets.TargetError, match="MISSING_TOKEN_X"):
        targets.call("http", cfg, "hi")
