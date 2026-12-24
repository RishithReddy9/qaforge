"""CLAUDE.md rule 15: MCP servers read project settings per call, never from the environment at import."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "mcp-servers"))

import _common  # noqa: E402
import code_local  # noqa: E402


def test_the_repository_folder_is_read_on_every_call_not_at_import(monkeypatch, tmp_path):
    assert not hasattr(code_local, "REPO")
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir(); second.mkdir()
    monkeypatch.setenv("CODE_REPO_PATH", str(first))
    assert code_local.repo_dir() == first.resolve()
    monkeypatch.setenv("CODE_REPO_PATH", str(second))                         # a later change is seen at once
    assert code_local.repo_dir() == second.resolve()


def test_a_workspace_folder_wins_and_a_workspace_without_one_is_refused(monkeypatch, tmp_path):
    import pytest
    monkeypatch.setenv("CODE_REPO_PATH", str(tmp_path))
    token = _common._ws.set({"source_path": str(tmp_path / "ws")})
    try:
        assert code_local.repo_dir() == (tmp_path / "ws").resolve()           # the gateway's mapping, not the env
    finally:
        _common._ws.reset(token)
    token = _common._ws.set({"source_path": ""})
    try:
        with pytest.raises(ValueError, match="no source folder"):
            code_local.repo_dir()                                              # never falls back to the env for a workspace
    finally:
        _common._ws.reset(token)
