"""SQLite upgrades for existing QAForge data directories."""
from __future__ import annotations

from sqlalchemy import text


def upgrade(engine) -> None:
    # Serialize startup migrations so concurrent starts cannot add the same column twice.
    with engine.begin() as conn:
        conn.execute(text("BEGIN IMMEDIATE"))
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(ask_evaluations)"))}
        if columns and "judge_status" not in columns:
            conn.execute(text("ALTER TABLE ask_evaluations ADD COLUMN judge_status VARCHAR(20) NOT NULL DEFAULT 'unsampled'"))
        if columns and "relevancy" not in columns:
            conn.execute(text("ALTER TABLE ask_evaluations ADD COLUMN relevancy FLOAT"))
