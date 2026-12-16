"""Loads governance/policy.yaml and answers questions about it."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from app.core.config import settings

DEFAULT_POLICY = Path(__file__).with_name("policy.yaml")


def policy_path() -> Path:
    return Path(settings.gov_policy_file) if settings.gov_policy_file else DEFAULT_POLICY


def _load(path: Path, mtime: float) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def policy() -> dict:
    p = policy_path()
    return _cached(str(p), p.stat().st_mtime)


@lru_cache(maxsize=8)
def _cached(path: str, mtime: float) -> dict:
    return _load(Path(path), mtime)


def pii_allow_names() -> frozenset[str]:
    """Lower-case names that PII redaction leaves alone (synthetic test-user handles, see policy.yaml)."""
    try:
        return frozenset(str(n).strip().lower() for n in policy().get("pii_allow_names") or [] if str(n).strip())
    except Exception:  # noqa: BLE001  (no policy file: nothing is allowed)
        return frozenset()


def is_production() -> bool:
    return settings.gov_environment == "production"
