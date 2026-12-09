from fastapi.testclient import TestClient

from app.main import app


def test_reports_render_and_escape():
    c = TestClient(app)
    for path in ("/api/reports/readiness.html", "/api/reports/system-card.html"):
        r = c.get(path)
        assert r.status_code == 200 and "<html" in r.text and "http://" not in r.text.split("<body>")[0]
    assert c.get("/api/reports/readiness").json()["readiness"]["checks"]
    assert c.get("/api/reports/audit.csv").text.startswith("ts,actor,action")
    assert c.get("/api/reports/run/nope").status_code == 404
    assert c.get("/api/governance/readiness").status_code == 200
    assert c.get("/api/governance/whoami", headers={"X-QAForge-User": "bob"}).json()["user"] == "bob"
