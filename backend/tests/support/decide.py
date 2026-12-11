"""Decisions as a person would send them."""


def approve_all(payload: dict, **extra) -> dict:
    """The review gate: every case approved, one by one."""
    return {"status": "approved", "decisions": [{"case_key": k, "decision": "approve"} for k in payload["case_keys"]], **extra}
