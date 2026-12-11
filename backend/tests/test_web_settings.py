"""U10: day-to-day settings are changed on the web, apply at once and survive a restart. Secrets cannot be set there."""
import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.config import settings
from app.db.models import AppSetting
from app.db.session import session_scope
from app.main import app
from app.services import app_settings
from app.testing import library


@pytest.fixture(autouse=True)
def restore(monkeypatch):
    from app.agents import clarification
    before = {k: app_settings.current(k) for k in app_settings.FIELDS}
    for k in app_settings.FIELDS:
        monkeypatch.delenv(k, raising=False)
    blocking = clarification.MAX_BLOCKING
    yield
    for k, f in app_settings.FIELDS.items():
        if f[6]:
            setattr(settings, f[6], before[k])
        os.environ.pop(k, None)
    clarification.MAX_BLOCKING = blocking
    with session_scope() as s:
        s.execute(delete(AppSetting))


def test_a_saved_value_applies_at_once_and_after_a_restart():
    web = TestClient(app)
    r = web.put("/api/admin/settings", json={"values": {"RESULT_MAX_AGE_DAYS": 7, "TRIAGE_CONFIDENCE_THRESHOLD": 0.8}})
    assert r.status_code == 200, r.text
    assert library.max_age_days() == 7 and settings.triage_confidence_threshold == 0.8
    os.environ.pop("RESULT_MAX_AGE_DAYS")
    settings.triage_confidence_threshold = 0.7          # as a fresh process would be
    app_settings.apply_saved()
    assert library.max_age_days() == 7 and settings.triage_confidence_threshold == 0.8
    shown = {x["key"]: x["value"] for x in web.get("/api/admin/settings").json()}
    assert shown["RESULT_MAX_AGE_DAYS"] == 7


@pytest.mark.parametrize("values", [{"GENAILAB_API_KEY": "x"}, {"ALLOW_EXTERNAL_FALLBACK": 1}, {"RESULT_MAX_AGE_DAYS": 0},
                                    {"TRIAGE_CONFIDENCE_THRESHOLD": 0}, {"MAX_BLOCKING_QUESTIONS": "many"},
                                    {"RESULT_MAX_AGE_DAYS": 10, "CI_POLL_SECONDS": 1}])
def test_secrets_and_unsafe_values_are_refused_and_nothing_changes(values):
    before = {k: app_settings.current(k) for k in app_settings.FIELDS}
    assert TestClient(app).put("/api/admin/settings", json={"values": values}).status_code == 422
    assert {k: app_settings.current(k) for k in app_settings.FIELDS} == before
