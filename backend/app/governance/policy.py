"""Loads governance/policy.yaml and answers questions about it."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

from app.core.config import settings

DEFAULT_POLICY = Path(__file__).with_name("policy.yaml")
LEVELS = ["L0", "L1", "L2", "L3"]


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


def is_production() -> bool:
    return settings.gov_environment == "production"


def max_autonomy_for(agent: str) -> str:
    a = policy().get("autonomy", {})
    return (a.get("overrides") or {}).get(agent) or a.get("max_level", "L3")


def level_ok(level: str, maximum: str) -> bool:
    return LEVELS.index(level) <= LEVELS.index(maximum) if level in LEVELS and maximum in LEVELS else False
