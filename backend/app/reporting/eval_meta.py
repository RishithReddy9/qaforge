"""What an eval run was run WITH, stored with its results so the trend report can tell runs apart."""
from __future__ import annotations

import hashlib

from app.core.config import ROOT_DIR


def golden_version() -> str:
    """A short fingerprint of the golden sets and thresholds: it changes when the exam changes."""
    h = hashlib.sha256()
    files = sorted((ROOT_DIR / "evals" / "golden").glob("*.json")) + [ROOT_DIR / "evals" / "thresholds.yaml"]
    for p in files:
        if p.exists():
            h.update(p.name.encode())
            h.update(p.read_text(encoding="utf-8").replace("\r\n", "\n").encode())
    return h.hexdigest()[:10]


def models() -> str:
    """'live' when real providers answered, 'fake' when the test double did (the test suite)."""
    from app.llm import gateway
    return "fake" if getattr(gateway.get_provider("genailab"), "name", "") == "fake" else "live"


def current() -> dict:
    return {"models": models(), "golden_version": golden_version()}
