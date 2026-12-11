"""A4: generated scripts run only inside an isolated container, with no secrets and no network but the application.

Docker is replaced by a recorder: these tests check what QAForge asks Docker to do, not Docker itself."""
from pathlib import Path

import pytest

from app.testing import script_runner
from tests.support import workspace

FILES = [{"path": "tests/generated/test_x.py", "content": "def test_x():\n    assert True\n"}]
OK = [{"ok": True}]


@pytest.fixture()
def docker(monkeypatch, library_ws):
    """A repository with a secret beside its tests, and a Docker that only takes notes."""
    (library_ws / "tests" / "pages").mkdir(parents=True)
    (library_ws / "tests" / "pages" / "loan_page.py").write_text("X = 1\n", encoding="utf-8")
    (library_ws / ".env").write_text("SECRET=hunter2\n", encoding="utf-8")
    (library_ws / "settings.py").write_text("KEY = 'abc'\n", encoding="utf-8")
    workspace.ensure("LIB", source_path=str(library_ws))
    workspace.settings("LIB", app_url="https://library.example.test")
    monkeypatch.setenv("SCRIPT_RUNNER_IMAGE", "runner:1")
    monkeypatch.setenv("GITHUB_ACTIONS_TOKEN", "ghp_do_not_leak_this_token_1234567890")
    calls, mounted, result = [], [], {"code": 0, "out": "1 passed"}

    def fake(args, timeout=60):
        calls.append(args)
        if args[0] == "run" and "-v" in args:
            root = Path(args[args.index("-v") + 1].rsplit(":/work:ro", 1)[0])
            mounted.extend(sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()))
            return result["code"], result["out"]
        return 0, ""

    monkeypatch.setattr(script_runner, "_docker", fake)
    return calls, mounted, result


def test_the_container_gets_only_the_tests_and_reaches_only_the_application(docker):
    calls, mounted, _ = docker
    assert script_runner.run("LIB", FILES, OK)["status"] == "passed"
    assert mounted == ["tests/generated/test_x.py", "tests/pages/loan_page.py"]            # no .env, no other source
    assert "ghp_do_not_leak" not in str(calls) and "--env-file" not in str(calls)
    (create,) = [c for c in calls if c[:2] == ["network", "create"]]
    assert "--internal" in create                                                         # no way out of this network
    (run,) = [c for c in calls if c[0] == "run" and "-v" in c]
    assert run[run.index("--network") + 1] == create[-1] and run.count("--network") == 1
    for flag in ("--read-only", "--cap-drop", "no-new-privileges", "--memory", "--pids-limit"):
        assert flag in run, flag
    assert [run[i + 1] for i, x in enumerate(run) if x == "-e"] == [
        "BASE_URL=https://library.example.test:443", "SAMPLE_APP_URL=https://library.example.test:443", "HOME=/tmp"]
    (forward,) = [c for c in calls if c[0] == "run" and "-d" in c]
    assert forward[-1] == "TCP:library.example.test:443"                                  # the one place it can reach
    assert calls[-1][:2] == ["network", "rm"]


def test_a_failing_test_is_reported_and_everything_is_cleaned_up(docker):
    calls, _, result = docker
    result.update(code=1, out="AssertionError\n1 failed")
    r = script_runner.run("LIB", FILES, OK)
    assert r["status"] == "failed" and "1 failed" in r["output"]
    assert any(c[:2] == ["rm", "-f"] for c in calls) and calls[-1][:2] == ["network", "rm"]


@pytest.mark.parametrize("why,setup", [
    ("SCRIPT_RUNNER_IMAGE", lambda m: m.delenv("SCRIPT_RUNNER_IMAGE")),
    ("Docker is not available", lambda m: m.setattr(script_runner, "_docker", lambda a, t=60: (1, "no daemon"))),
])
def test_without_isolation_nothing_runs_and_it_says_so(docker, monkeypatch, why, setup):
    calls = docker[0]
    setup(monkeypatch)
    r = script_runner.run("LIB", FILES, OK)
    assert r["status"] == "not_run" and why in r["detail"]
    assert not [c for c in calls if c[0] == "run"]


def test_code_the_check_flagged_is_never_run(docker):
    r = script_runner.run("LIB", FILES, [{"ok": False, "issues": ["Import not allowed: os"]}])
    assert r["status"] == "not_run" and not docker[0]


def test_the_reviewer_is_shown_the_result():
    """Without a runner configured, the approval says the scripts were not run."""
    from app.workflows import automation
    state = {"run_id": "r", "story_key": "S-1", "scripts": {"files": [], "validations": [], "covers": [], "run": {"status": "not_run", "detail": "Not run: x."}}}
    seen = {}
    original = automation.gate
    automation.gate = lambda s, g, t, payload, **k: seen.update(payload) or (_ for _ in ()).throw(RuntimeError("stop"))
    try:
        with pytest.raises(RuntimeError):
            automation.automation_gate(state)
    finally:
        automation.gate = original
    assert seen["run"]["status"] == "not_run"
