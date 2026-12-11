"""The day-to-day settings an admin changes on the web (U10). A saved value wins over `.env` and applies at once.
What starts the server, secrets, TLS and where data may be sent stay in `.env`."""
from __future__ import annotations

import os
from typing import Any, Optional

from sqlalchemy import select

from app.core.config import settings
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import AppSetting
from app.db.session import session_scope

# key -> (label, what it does, type, lowest, highest, default, attribute of `settings`)
FIELDS: dict[str, tuple[str, str, type, float, float, float, Optional[str]]] = {
    "RESULT_MAX_AGE_DAYS": ("A test result expires after (days)", "An older pass counts as not run.", int, 1, 365, 30, None),
    "SYNC_INTERVAL_MINUTES": ("Read Jira, Confluence and code every (minutes)", "0 means only when someone presses Sync.", int, 0, 1440, 15, None),
    "CI_POLL_SECONDS": ("Look for new CI results every (seconds)", "", int, 15, 3600, 60, "ci_poll_seconds"),
    "CI_AUTO_TRIAGE_HOURS": ("Sort failures from runs newer than (hours)", "Older failures are left for a person to start.", int, 0, 168, 6, "ci_auto_triage_hours"),
    "TRIAGE_CONFIDENCE_THRESHOLD": ("Ask a person when QAForge is less sure than", "0.7 means 70% sure about why a test failed.", float, 0.5, 0.95, 0.7, "triage_confidence_threshold"),
    "MAX_BLOCKING_QUESTIONS": ("Most questions per story", "The rest become assumptions shown on the story.", int, 0, 10, 3, "max_blocking_questions"),
    "RUN_TOKEN_BUDGET": ("Token budget for one piece of work", "The work stops when it is used up.", int, 20_000, 2_000_000, 400_000, "run_token_budget"),
}


class SettingsError(Exception):
    pass


def current(key: str) -> Any:
    _, _, kind, _, _, default, attr = FIELDS[key]
    if attr:
        return getattr(settings, attr)
    try:
        return kind(os.getenv(key) or default)
    except ValueError:
        return kind(default)


def listing() -> list[dict]:
    return [{"key": k, "label": f[0], "help": f[1], "min": f[3], "max": f[4], "step": 0.05 if f[2] is float else 1, "value": current(k)}
            for k, f in FIELDS.items()]


def _parse(key: str, value: Any) -> Any:
    if key not in FIELDS:
        raise SettingsError(f"{key} cannot be set here")
    label, _, kind, low, high = FIELDS[key][:5]
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise SettingsError(f"{label}: give a number")
    if not low <= number <= high or (kind is int and number != int(number)):
        raise SettingsError(f"{label}: between {low:g} and {high:g}")
    return kind(number)


def _apply(key: str, value: Any) -> None:
    os.environ[key] = str(value)
    if attr := FIELDS[key][6]:
        setattr(settings, attr, value)
    if key == "MAX_BLOCKING_QUESTIONS":
        from app.agents import clarification
        clarification.MAX_BLOCKING = value


def save(values: dict, user: str) -> list[dict]:
    """All or nothing: one bad value changes none."""
    parsed = {k: _parse(k, v) for k, v in values.items()}
    changed = {k: v for k, v in parsed.items() if v != current(k)}
    with session_scope() as s:
        for k, v in changed.items():
            s.merge(AppSetting(key=k, value=str(v), updated_by=user, updated_at=utcnow()))
    for k, v in changed.items():
        _apply(k, v)
    if changed:
        audit(user, "settings_changed", ", ".join(changed)[:200], changed)
    return listing()


def apply_saved() -> None:
    """At start-up. A value that is no longer valid is ignored."""
    with session_scope() as s:
        rows = [(r.key, r.value) for r in s.scalars(select(AppSetting))]
    for k, v in rows:
        try:
            _apply(k, _parse(k, v))
        except SettingsError:
            continue
