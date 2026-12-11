"""A throwaway copy of the sample app as its own git repository.

Tests cannot rely on sample-app/.git: only the setup script creates it. Without it, git walks up to the QAForge
repository and the code tools make their branches there."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[3] / "sample-app"
BRANCH = "master"            # not "main": some tests push to a bare remote that already has an unrelated main
CHANGED = ["app/refunds.py", "app/templates.py"]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=T", "-c", "commit.gpgsign=false", *args],
                   cwd=repo, check=True, capture_output=True)


def make(dest: Path) -> Path:
    """Two commits, as the setup script makes them: the first refund screen, then the change that broke its test."""
    shutil.copytree(SAMPLE, dest, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__", ".pytest_cache",
                                                                "reports", ".playwright-mcp"))
    latest = {p: (dest / p).read_bytes() for p in CHANGED}
    _git(dest, "init", "-q", "-b", BRANCH)
    for p in CHANGED:
        (dest / p).write_bytes((dest / "_history/v1" / p).read_bytes())
    _git(dest, "add", "-A")
    _git(dest, "commit", "-qm", "Refunds v1: partial refund API and refund panel")
    for p, content in latest.items():
        (dest / p).write_bytes(content)
    _git(dest, "add", "-A")
    _git(dest, "commit", "-qm", "Refactor refund form (new button ids, test ids) and rounding helper")
    return dest
