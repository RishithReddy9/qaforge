"""Decisions as a person would send them."""


def approve_all(payload: dict, **extra) -> dict:
    """The review gate: every case approved, one by one."""
    return {"status": "approved", "decisions": [{"case_key": k, "decision": "approve"} for k in payload["case_keys"]], **extra}



def pending(run_id: str) -> list:
    from sqlalchemy import select

    from app.db.models import Approval
    from app.db.session import session_scope
    with session_scope() as s:
        return [(a.id, a.gate, a.payload) for a in s.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status == "pending"))]


def approve_quarantine(run_id: str) -> None:
    from app.workflows import engine
    (approval, gate, _), = pending(run_id)
    assert gate == "quarantine"
    engine.resume(run_id, approval, {"status": "approved"}, user="lead1", wait=True)
