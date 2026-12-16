"""Run generated tests in a prebuilt, explicitly configured Docker image with no network."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path, PurePosixPath

from app.guardrails.output_guards import _SECRET_RE
from app.workspaces.context import source_dir

_FILES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".toml", ".ini", ".txt", ".html", ".css", ".yml", ".yaml", ".csv"}
_SENSITIVE_NAME = re.compile(r"(?:^|[._-])(?:env|secret|secrets|credential|credentials|key|keys|token|tokens)(?:$|[._-])", re.I)
_CREDENTIAL = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:gh[pousr]_|github_pat_|Bearer\s+)[A-Za-z0-9_.-]{16,}", re.I)


def _copy_project(root: Path, destination: Path) -> None:
    listed = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True, timeout=10)
    total, count = 0, 0
    for relative in listed.stdout.decode("utf-8").split("\0"):
        path = PurePosixPath(relative)
        if not relative or path.is_absolute() or ".." in path.parts or path.suffix.lower() not in _FILES:
            continue
        if any(part.startswith(".") or _SENSITIVE_NAME.search(part) for part in path.parts):
            continue
        source = root.joinpath(*path.parts)
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(root):
            continue
        if source.stat().st_size > 1_000_000:
            continue
        raw = source.read_bytes()
        text = raw.decode("utf-8", errors="replace")
        if _SECRET_RE.search(text) or _CREDENTIAL.search(text):
            continue
        total, count = total + len(raw), count + 1
        if total > 25_000_000 or count > 4_000:
            raise ValueError("The repository exceeds the isolated runner input limit.")
        target = destination.joinpath(*path.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)


def run_tests(project: str, target: dict, files: dict[str, str]) -> dict:
    image = os.getenv("QAFORGE_ISOLATED_TEST_IMAGE", "").strip()
    docker = shutil.which("docker")
    root = source_dir(project)
    if not image or not docker or not root:
        return {"status": "not run", "detail": "No isolated test runner is configured."}
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./:_@-]{0,240}", image):
        return {"status": "not run", "detail": "The configured test runner image name is invalid."}
    if target["kind"] == "browser":
        return {"status": "not run", "detail": "Browser tests need the running application: they run in CI after approval."}
    # API tests run too: the runner has no network, so they pass only where the project serves its API in-process
    # (for example a TestClient when BASE_URL is unset). One that needs the deployed app is sorted as "needs the app".

    framework = target["framework"]
    package = PurePosixPath(target["root"])
    paths = [str(PurePosixPath(name).relative_to(package)) for name in files]
    if framework == "pytest":
        executable, args = "python", ["-m", "pytest", "-q", "-rA", "--tb=short", "--no-header", "-p", "no:cacheprovider", *paths]
    else:
        executable = f"/opt/qaforge/node_modules/.bin/{framework}"
        args = ["--runInBand", "--runTestsByPath", *paths] if framework == "jest" else ["run", *paths]

    with tempfile.TemporaryDirectory(prefix="qaforge-test-run-") as directory:
        staged = Path(directory)
        try:
            _copy_project(root.resolve(), staged)
            for name, content in files.items():
                file = staged.joinpath(*PurePosixPath(name).parts)
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(content, encoding="utf-8")
        except (OSError, ValueError, subprocess.SubprocessError):
            return {"status": "not run", "detail": "The repository could not be staged safely for isolated validation."}
        name = f"qaforge-test-{uuid.uuid4().hex}"
        command = [docker, "run", "--rm", "--name", name, "--pull", "never", "--network", "none", "--read-only",
                   "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "128", "--memory", "768m",
                   "--cpus", "1", "--user", "65532:65532", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m",
                   "--env", "HOME=/tmp", "--env", "PYTHONDONTWRITEBYTECODE=1", "--env", "NODE_PATH=/opt/qaforge/node_modules",
                   "--mount", f"type=bind,source={staged},target=/workspace,readonly", "--workdir", f"/workspace/{package}",
                   "--entrypoint", executable, image, *args]
        try:
            execution = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90, check=False)
        except subprocess.TimeoutExpired:
            subprocess.run([docker, "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=False)
            return {"status": "failed", "detail": "The isolated test run exceeded 90 seconds."}
        except OSError:
            return {"status": "not run", "detail": "Docker could not start the isolated test runner."}
        if execution.returncode in (125, 126, 127):
            return {"status": "not run", "detail": "The runner image or expected test executable is unavailable."}
        tests = parse_pytest(execution.stdout.decode("utf-8", errors="replace")) if framework == "pytest" else []
        if execution.returncode:
            failed = sum(t["status"] in ("failed", "error") for t in tests)
            return {"status": "failed", "tests": tests,
                    "detail": f"{failed} of {len(tests)} tests failed in the isolated runner." if tests
                    else f"The isolated test command exited with status {execution.returncode}."}
        return {"status": "passed", "tests": tests, "detail": "The tests passed in the network-disabled isolated runner."}


_SUMMARY = re.compile(r"^(PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\s+(\S+?)(?:\s+-\s+(.*))?$")


def parse_pytest(output: str) -> list[dict]:
    """Per-test results from pytest's -rA short summary. Messages are trimmed and screened for secrets."""
    tests: list[dict] = []
    seen: set[str] = set()
    for line in output.splitlines():
        m = _SUMMARY.match(line.strip())
        if not m or m.group(2) in seen:
            continue
        seen.add(m.group(2))
        message = (m.group(3) or "")[:500]
        if _SECRET_RE.search(message) or _CREDENTIAL.search(message):
            message = "(message withheld: it looks like it contains a secret)"
        tests.append({"name": m.group(2), "status": {"PASSED": "passed", "XPASS": "passed", "FAILED": "failed", "ERROR": "error",
                                                     "SKIPPED": "skipped", "XFAIL": "skipped"}[m.group(1)], "message": message})
    return tests
