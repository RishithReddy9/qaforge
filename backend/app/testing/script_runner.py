"""Run generated test scripts BEFORE a person reviews them, but only inside an isolated container (A4).

Nobody has read this code yet, so it runs with:
  * no secrets: nothing from the server's environment is passed in, and only the repository's test files are mounted;
  * no network except the application under test: the container sits on an internal Docker network whose only other
    member forwards one host and port;
  * a read-only file system, no capabilities, and limits on memory, processes and time.

Needs Docker on the server and SCRIPT_RUNNER_IMAGE (see deploy/script-runner.Dockerfile). Without them the scripts are
NOT run, and the reviewer is told so. There is no fallback that runs them on the server itself."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from app.core.observability import audit
from app.core.redaction import clean
from app.workspaces import context as wsx

log = logging.getLogger("qaforge.runner")
FORWARDER_IMAGE = "alpine/socat:1.8.0.3"
TIMEOUT_S = 300
_LOCAL = {"localhost", "127.0.0.1", "::1"}


def _image() -> str:
    return os.getenv("SCRIPT_RUNNER_IMAGE", "").strip()


def _docker(args: list[str], timeout: int = 60) -> tuple[int, str]:
    try:
        r = subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"stopped after {timeout} seconds"
    except OSError as e:
        return 127, str(e)
    return r.returncode, (r.stdout + r.stderr)


def unavailable() -> str:
    """Why scripts cannot be run here; '' when they can."""
    if not _image():
        return "no isolated runner is set up on this server (SCRIPT_RUNNER_IMAGE)"
    if _docker(["version", "--format", "{{.Server.Version}}"], 20)[0] != 0:
        return "Docker is not available on this server"
    return ""


def available() -> bool:
    return not unavailable()


def _not_run(why: str) -> dict:
    return {"status": "not_run", "detail": f"Not run: {why}.", "output": ""}


def _copy_tests(source: Path, dest: Path, files: list[dict]) -> list[str]:
    """The repository's test code and the generated files. Nothing else: no .env, no .git, no application secrets."""
    wanted = [p for pattern in ("tests/**/*.py", "pages/**/*.py", "conftest.py", "pytest.ini", "quarantine.json") for p in source.glob(pattern)]
    for p in wanted:
        if p.is_file() and not p.is_symlink() and p.stat().st_size < 500_000:
            target = dest / p.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, target)
    written = []
    for f in files:
        rel = PurePosixPath(f["path"].replace("\\", "/"))
        if rel.is_absolute() or ".." in rel.parts or ":" in f["path"]:
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f["content"], encoding="utf-8")
        written.append(str(rel))
    return written


def run(project: str, files: list[dict], validations: list[dict]) -> dict:
    """{status: passed | failed | not_run, detail, output}."""
    if not files:
        return _not_run("no script was written")
    if any(not v.get("ok") for v in validations):
        return _not_run("the code check found a problem")
    if why := unavailable():
        return _not_run(why)
    url = wsx.mapping(project)["app_url"]
    parts = urlsplit(url or "")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return _not_run("the workspace has no application address")
    source = wsx.source_dir(project)
    if not source:
        return _not_run("the repository has not been downloaded")

    host, port = parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
    local = host in _LOCAL
    alias = "app-under-test" if local else host       # the same name inside, so HTTPS certificates still match
    inside = f"{parts.scheme}://{alias}:{port}{parts.path}"
    tag = uuid.uuid4().hex[:10]
    net, forward, runner = f"qaforge-net-{tag}", f"qaforge-forward-{tag}", f"qaforge-run-{tag}"
    limits = ["--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "256"]
    with tempfile.TemporaryDirectory(prefix="qaforge-run-") as tmp:
        written = _copy_tests(Path(source), Path(tmp), files)
        tests = [f for f in written if PurePosixPath(f).name.startswith("test_")]
        if not tests:
            return _not_run("no test file was written")
        try:
            steps = [
                ["network", "create", "--internal", net],
                ["run", "-d", "--rm", "--name", forward, "--read-only", "--memory", "128m", *limits,
                 *(["--add-host", "host.docker.internal:host-gateway"] if local else []),
                 FORWARDER_IMAGE, f"TCP-LISTEN:{port},fork,reuseaddr", f"TCP:{'host.docker.internal' if local else host}:{port}"],
                ["network", "connect", "--alias", alias, net, forward],
            ]
            for step in steps:
                code, out = _docker(step, 120)
                if code != 0:
                    return _not_run(f"the isolated network could not be set up ({clean(out.strip())[:200]})")
            code, out = _docker(["run", "--rm", "--name", runner, "--network", net, "--read-only", "--tmpfs", "/tmp:size=512m",
                                 "--memory", "1g", "--cpus", "1", *limits, "--user", "1000:1000",
                                 "-v", f"{tmp}:/work:ro", "-w", "/work",
                                 "-e", f"BASE_URL={inside}", "-e", f"SAMPLE_APP_URL={inside}", "-e", "HOME=/tmp",
                                 _image(), "python", "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--base-url={inside}", *tests],
                                TIMEOUT_S)
        finally:
            _docker(["rm", "-f", runner, forward], 60)
            _docker(["network", "rm", net], 60)
    status = "passed" if code == 0 else "failed"
    if code in (125, 126, 127):                       # docker or the image failed, not the test
        return _not_run(f"the runner could not start ({clean(out.strip())[-200:]})")
    audit("automation_engineer", "generated_scripts_run", project, {"status": status, "files": tests})
    return {"status": status, "detail": "Passed against the application." if status == "passed" else "Failed when run against the application.",
            "output": clean(out)[-4000:]}
