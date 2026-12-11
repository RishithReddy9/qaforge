"""G4: changing history, deleting the seals and sealing again used to verify as intact."""
import os
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

FLOW = textwrap.dedent("""
    from sqlalchemy import delete, update
    from app.core.observability import audit
    from app.db.models import AuditEvent, AuditSeal
    from app.db.session import init_db, session_scope
    from app.governance import audit_seal
    init_db()
    audit("alice", "approved_release", "R1", {})
    audit("bob", "other", "x", {})
    audit_seal.seal()
    assert audit_seal.verify()["ok"] and audit_seal.verify()["anchors"] == 1

    # the cover-up: rewrite history, remove the seals, seal again
    with session_scope() as s:
        s.execute(update(AuditEvent).where(AuditEvent.action == "approved_release").values(actor="mallory"))
        s.execute(delete(AuditSeal))
    audit_seal.seal()
    v = audit_seal.verify()
    assert not v["ok"], v
    assert any("anchor" in p and "no longer match" in p for p in v["problems"]), v
    assert any("seals deleted" in p for p in v["problems"]), v

    # editing the anchor file is noticed too
    f = audit_seal.anchor_file()
    f.write_text(f.read_text(encoding="utf-8").replace('"count": 2', '"count": 1', 1), encoding="utf-8")
    assert "the anchor file has been edited" in audit_seal.verify()["problems"]
    print("ANCHOR-OK")
""")


def test_deleted_and_recreated_seals_are_detected(tmp_path):
    env = {**os.environ, "QAFORGE_DATA_DIR": str(tmp_path / "data"), "QAFORGE_SKIP_DOTENV": "1", "PYTHONPATH": str(ROOT / "backend")}
    env.pop("AUDIT_ANCHOR_FILE", None)
    r = subprocess.run([sys.executable, "-c", FLOW], cwd=ROOT / "backend", env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=200)
    assert "ANCHOR-OK" in r.stdout, (r.stdout + r.stderr)[-3000:]
