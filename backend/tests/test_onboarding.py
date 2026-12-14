"""One-time onboarding: scan, draft, confirm, version, drift, agent context."""
from __future__ import annotations


import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.onboarding import scanner, service

client = TestClient(app)


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setenv("ONBOARDING_ROOTS", str(tmp_path))
    root = tmp_path / "shop"
    (root / "src" / "payments").mkdir(parents=True)
    (root / "src" / "catalog").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / "requirements.txt").write_text("fastapi\npytest\nplaywright\n")
    (root / "src" / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n")
    (root / "src" / "payments" / "api.py").write_text('@app.get("/refunds")\ndef a(): ...\n@app.post("/refunds")\ndef b(): ...\n')
    (root / "src" / "catalog" / "api.py").write_text('@app.get("/items")\ndef c(): ...\n')
    (root / "tests" / "test_a.py").write_text("def test_a(): pass\n")
    (root / ".github" / "workflows" / "ci.yml").write_text("name: ci\n")
    (root / ".env").write_text("SECRET_TOKEN=do-not-read\n")
    (root / ".env.example").write_text("DB_URL=\nAPI_KEY=\n")
    (root / "server.pem").write_text("-----BEGIN PRIVATE KEY-----\nX\n-----END PRIVATE KEY-----\n")
    return root


def test_scan_finds_stack_modules_routes_and_never_reads_secrets(sample):
    sc = scanner.scan(str(sample))
    assert "Python" in sc["languages"] and "FastAPI" in sc["frameworks"] and "pytest" in sc["test_frameworks"]
    assert sc["commands"]["test"] == "pytest" and sc["commands"]["start"].startswith("uvicorn ")
    assert {m["name"] for m in sc["modules"]} == {"payments", "catalog"}
    assert {"GET /refunds", "POST /refunds", "GET /items"} <= {f"{r['method']} {r['path']}" for r in sc["routes"]}
    assert sc["ci_files"] and sc["env_vars"] == ["DB_URL", "API_KEY"]
    assert "do-not-read" not in str(sc) and "PRIVATE KEY" not in str(sc)
    assert sc["port"] == "8000"


def test_git_remote_credentials_are_stripped(sample):
    (sample / ".git").mkdir()
    (sample / ".git" / "config").write_text('[remote "origin"]\n\turl = https://user:ghp_secret@github.com/acme/shop.git\n')
    assert scanner.scan(str(sample))["git"]["remote"] == "https://github.com/acme/shop.git"


def test_path_outside_allowed_roots_is_refused(sample, tmp_path_factory):
    other = tmp_path_factory.mktemp("elsewhere")
    with pytest.raises(PermissionError):
        service.check_path(str(other))


def test_draft_edit_confirm_version_and_use(sample):
    d = client.post("/api/onboarding/apps/draft", json={"app_key": "shop", "path": str(sample), "name": "Shop"}).json()
    assert d["status"] == "draft" and d["version"] == 1
    assert {m["name"] for m in d["profile"]["modules"]} == {"payments", "catalog"}
    assert next(m for m in d["profile"]["modules"] if m["name"] == "payments")["risk"] == "high"
    assert any("base URL" in g for g in d["gaps"]) is False            # port detected, so base_url is filled
    # a missing required field blocks confirmation
    client.put(f"/api/onboarding/profiles/{d['id']}", json={"profile": {"run": {**d["profile"]["run"], "test": ""}}}).json()
    assert client.post(f"/api/onboarding/profiles/{d['id']}/confirm", json={}).status_code == 409
    client.put(f"/api/onboarding/profiles/{d['id']}", json={"profile": {"run": {**d["profile"]["run"], "test": "pytest -q"}}})
    ok = client.post(f"/api/onboarding/profiles/{d['id']}/confirm", json={"note": "checked"}).json()
    assert ok["status"] == "confirmed" and ok["confirmed_by"]
    assert client.put(f"/api/onboarding/profiles/{d['id']}", json={"profile": {"name": "x"}}).status_code == 409   # confirmed = locked
    assert "pytest -q" in service.profile_block("SHOP") and "payments" in service.profile_block("SHOP")
    rev = client.post("/api/onboarding/apps/SHOP/revise").json()
    assert rev["version"] == 2 and rev["status"] == "draft"
    c2 = client.post(f"/api/onboarding/profiles/{rev['id']}/confirm", json={}).json()
    vs = service.versions("SHOP")
    assert [v["status"] for v in vs] == ["confirmed", "superseded"] and c2["version"] == 2


def test_drift_detected_after_the_repo_changes(sample):
    d = client.post("/api/onboarding/apps/draft", json={"app_key": "drift1", "path": str(sample)}).json()
    client.post(f"/api/onboarding/profiles/{d['id']}/confirm", json={})
    assert client.get("/api/onboarding/apps/DRIFT1/drift").json()["drifted"] is False
    (sample / "src" / "orders").mkdir()
    (sample / "src" / "orders" / "api.py").write_text('@app.delete("/orders/1")\ndef d(): ...\n')
    ch = client.get("/api/onboarding/apps/DRIFT1/drift").json()
    assert ch["drifted"] and any("orders" in c for c in ch["changes"])


def test_verify_reports_missing_pieces(sample):
    d = client.post("/api/onboarding/apps/draft", json={"app_key": "ver", "path": str(sample)}).json()
    checks = client.post(f"/api/onboarding/profiles/{d['id']}/verify", json={"check_url": False}).json()
    assert any(c["check"] == "The code can be read" and c["ok"] for c in checks)


def test_scan_finds_flat_modules_inside_app_dir(tmp_path):
    root = tmp_path / "flat"
    (root / "app").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "requirements.txt").write_text("fastapi\npytest\n")
    (root / "app" / "__init__.py").write_text("")
    (root / "app" / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n")
    (root / "app" / "refunds.py").write_text("def refund(): pass\n")
    (root / "tests" / "test_refunds.py").write_text("def test_r(): pass\n")

    sc = scanner.scan(str(root))
    assert {m["name"] for m in sc["modules"]} == {"main", "refunds"}


def test_readiness_has_onboarding_warning_not_blocker():
    from app.governance.readiness import release_readiness
    r = release_readiness()
    c = next(x for x in r["checks"] if x["id"] == "app_onboarded")
    assert c["severity"] == "warning"
