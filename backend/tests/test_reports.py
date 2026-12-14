from fastapi.testclient import TestClient

from app.main import app


def test_reports_render_and_escape():
    c = TestClient(app)
    for path in ("/api/reports/readiness.html", "/api/reports/system-card.html"):
        r = c.get(path)
        assert r.status_code == 200 and "<html" in r.text and "http://" not in r.text.split("<body>")[0]
    assert c.get("/api/reports/readiness").json()["readiness"]["checks"]
    assert c.get("/api/governance/audit/export.csv").text.startswith("time (UTC),who,action")      # the one audit export
    assert c.get("/api/reports/run/nope").status_code == 404
