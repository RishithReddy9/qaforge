"""What was removed stays removed: the product code and the UI do not mention it."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PRODUCT = ["backend/app", "backend/requirements.txt", "mcp-servers", "frontend/app", "frontend/components", "frontend/lib",
           "scripts", "deploy", ".github", ".env.example"]
SKIP = {"__pycache__", "node_modules", ".next"}
KEPT = {"the autonomy setting": {"backend/app/db/models.py"},      # columns are never dropped from the database
        "the default project": {"backend/app/workspaces/service.py"}}    # the one-time upgrade reads the old variable

REMOVED = {
    "Jenkins": r"jenkins",
    "Slack": r"slack|notify_mock",
    "the default project": r"default_project|is_default|ensure_default",
    "demo mode and the built-in simulators": r"ATLASSIAN_MODE|\bCI_MODE|DEMO_MODE|demo_mode|seed_demo|atlassian_mock|ci_mock|mock_state",
    "the IDE server": r"qaforge_mcp|setup_claude_code|CLAUDE_CODE_START|\bIDE\b",
    "the autonomy setting": r"autonomy",
    "the test database and Figma tools": r"testdb|figma|design_mock|openapi\.get_spec",
    "machine tokens and webhooks": r"QAFORGE_(API|GATE|WEBHOOK)_TOKEN|/webhooks?/|webhook_token",
}


def mentions(pattern: str) -> list[str]:
    found = []
    for entry in PRODUCT:
        top = ROOT / entry
        for f in [top] if top.is_file() else sorted(top.rglob("*")):
            if f.is_file() and f.name != ".env" and not SKIP & set(f.parts):
                if re.search(pattern, f.read_text(encoding="utf-8", errors="ignore"), re.IGNORECASE):
                    found.append(f.relative_to(ROOT).as_posix())
    return found


@pytest.mark.parametrize("what", sorted(REMOVED))
def test_the_product_does_not_mention_it(what):
    assert sorted(set(mentions(REMOVED[what])) - KEPT.get(what, set())) == []
