#!/usr/bin/env python3
"""QAForge task runner (works on Windows, macOS and Linux — no Makefile, no Docker).

Usage:  python scripts/dev.py <command>

  setup       install Python + Node dependencies and initialize the database
  dev         start the QAForge API (8000) and web app (3000). Ctrl+C stops both.
  api         start only the API
  reset       wipe data/ and re-seed (keeps dependencies)
  demo        start QAForge with the optional sample app (8100)
  ingest      (re)index Jira / Confluence / TestRail / API spec / code into the RAG store
  models      smoke-test every configured model (GenAI Lab, Groq, Gemini) and list live model ids
  mcp-tools   list the tools exposed by every enabled MCP server
  connect-check   test the connection to every real system enabled in .env (Jira, Confluence, GitHub, browser)
  seed-real   load the demo scenario into your real Jira / Confluence / GitHub Actions  (optional: one system name)
  browsers    install Playwright + Chromium so the sample app's UI tests can run
  push-sample     upload changed sample-app files to your GitHub repo (GITHUB_REPO), triggers a new CI run
  context-draft   draft project_context.yaml facts from ingested docs into project_context.draft.yaml (review, then paste)
  evals       run the evaluation suite and print a scorecard
  test        run the backend test suite (uses a test-only fake model, no keys needed)
  check       compile + tests + evals (quality gate)
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
FRONTEND = ROOT / "frontend"
SAMPLE = ROOT / "sample-app"
DATA = Path(os.getenv("QAFORGE_DATA_DIR", ROOT / "data"))


def _venv_python() -> Path:
    return ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _python() -> str:
    """Use the active virtualenv, else the repo's .venv if present, else the current interpreter."""
    if sys.prefix != sys.base_prefix:
        return sys.executable
    vp = _venv_python()
    return str(vp) if vp.exists() else sys.executable


def _base_env() -> dict[str, str]:
    env = {**os.environ, "PYTHONPATH": str(BACKEND) + os.pathsep + os.environ.get("PYTHONPATH", ""), "PYTHONIOENCODING": "utf-8"}
    ca = env.get("REQUESTS_CA_BUNDLE", "").strip()
    if not env.get("SSL_CERT_FILE", "").strip() and ca and Path(ca).is_file():
        env["SSL_CERT_FILE"] = ca
    return env


PY = _python()
ENV = _base_env()


def run(cmd: list[str], cwd: Path = ROOT, env: dict | None = None, check: bool = True) -> int:
    print(f"\n$ {' '.join(cmd)}   (in {cwd.relative_to(ROOT) if cwd != ROOT else '.'})")
    r = subprocess.run(cmd, cwd=cwd, env=env or ENV)
    if check and r.returncode != 0:
        sys.exit(r.returncode)
    return r.returncode


def npm_exe() -> str | None:
    """Windows ships both an extensionless `npm` shell script (not runnable: WinError 193) and `npm.cmd`."""
    if os.name == "nt":
        return shutil.which("npm.cmd") or shutil.which("npm.exe")
    return shutil.which("npm")


def npm() -> str:
    exe = npm_exe()
    if not exe:
        sys.exit("npm not found: install Node.js 20+ (https://nodejs.org) to run the web app.")
    return exe


def ensure_env() -> None:
    if not (ROOT / ".env").exists():
        shutil.copy(ROOT / ".env.example", ROOT / ".env")
        print("Created .env from .env.example — fill in GENAILAB_BASE_URL / GENAILAB_API_KEY (and GROQ / GEMINI keys).")


# --------------------------------------------------------------------------------- setup
def init_sample_git() -> None:
    if (SAMPLE / ".git").exists():
        return
    if not shutil.which("git"):
        print("git not found: skipping sample-app history (impact analysis and patches need git).")
        return
    g = ["git", "-c", "user.name=ShopPay Dev", "-c", "user.email=dev@shoppay.test"]
    changed = ["app/refunds.py", "app/templates.py"]
    backup = {p: (SAMPLE / p).read_text(encoding="utf-8") for p in changed}
    try:
        for p in changed:
            (SAMPLE / p).write_text((SAMPLE / "_history/v1" / p).read_text(encoding="utf-8"), encoding="utf-8")
        run(["git", "init", "-q"], SAMPLE)
        if not (SAMPLE / ".gitignore").exists():
            (SAMPLE / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n", encoding="utf-8")
        run(["git", "add", "-A"], SAMPLE)
        run([*g, "commit", "-q", "-m", "Refunds v1: partial refund API and refund panel"], SAMPLE)
    finally:
        for p, content in backup.items():
            (SAMPLE / p).write_text(content, encoding="utf-8")
    run(["git", "add", "-A"], SAMPLE)
    run([*g, "commit", "-q", "-m", "Refactor refund form (new button ids, test ids) and rounding helper"], SAMPLE)


def init_data() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    run([PY, "seed/build_seed.py"])
    run([PY, "-c", "from app.db.session import init_db; init_db(); print('database ready')"], BACKEND)


def _ensure_venv() -> str:
    global PY
    if sys.prefix != sys.base_prefix:
        return sys.executable
    vp = _venv_python()
    if not vp.exists():
        run([sys.executable, "-m", "venv", str(ROOT / ".venv")])
    PY = str(vp)
    return PY


def _spacy_model_ready(py: str, model: str = "en_core_web_lg") -> bool:
    r = subprocess.run([py, "-c", f"import importlib.util, sys; sys.exit(0 if importlib.util.find_spec({model!r}) else 1)"],
                       cwd=ROOT, env=ENV)
    return r.returncode == 0


def cmd_setup() -> None:
    ensure_env()
    py = _ensure_venv()
    req_files = ["backend/requirements.txt", "backend/requirements-safety.txt", "backend/requirements-eval.txt"]
    req_args = [arg for rel in req_files if (ROOT / rel).exists() for arg in ("-r", rel)]
    run([py, "-m", "pip", "install", *req_args])
    if not _spacy_model_ready(py):
        run([py, "-m", "spacy", "download", "en_core_web_lg"])
    if npm_exe():
        run([npm(), "install"], FRONTEND)
    else:
        print("npm not found: skipping web app install (install Node.js 20+ and re-run setup).")
    init_sample_git()
    run([py, "-c", "from app.db.session import init_db; init_db(); print('database ready')"], BACKEND)
    print("\nSetup complete. Next:  python scripts/dev.py models   (check GenAI Lab)  then  python scripts/dev.py dev")


def cmd_reset() -> None:
    for name in ("qaforge.db", "qaforge.db-wal", "qaforge.db-shm", "checkpoints.db", "checkpoints.db-wal", "checkpoints.db-shm"):
        (DATA / name).unlink(missing_ok=True)
    shutil.rmtree(DATA / "mock_state", ignore_errors=True)
    if (SAMPLE / ".git").exists():
        # delete branches created by QAForge
        out = subprocess.run(["git", "branch", "--list", "qaforge/*"], cwd=SAMPLE, capture_output=True, text=True).stdout
        for b in [l.strip("* ").strip() for l in out.splitlines() if l.strip()]:
            subprocess.run(["git", "branch", "-D", b], cwd=SAMPLE, capture_output=True)
    init_sample_git()
    init_data()
    cmd_ingest()


def cmd_ingest() -> None:
    run([PY, "-c", "from app.core.observability import setup_logging; setup_logging();"
                   "from app.db.session import init_db; init_db();"
                   "from app.rag.ingest import ingest_all; from app.services.ops import sync_ci;"
                   "print(ingest_all()); print(sync_ci('PAY'));"
                   "from app.mcp_client.gateway import mcp_gateway; mcp_gateway.shutdown()"], BACKEND)


def cmd_push_sample() -> None:
    """Upload changed sample-app files (e.g. after merging a self-healing branch) to the GitHub repo in GITHUB_REPO."""
    run([PY, str(ROOT / "scripts" / "seed_real.py"), "github-push"], ROOT, check=False)


def cmd_context_draft() -> None:
    """Draft glossary + decided facts from ingested documents into project_context.draft.yaml (review, then paste)."""
    out = ROOT / "project_context.draft.yaml"
    run([PY, "-c", "from app.core.observability import setup_logging; setup_logging();"
                   "from app.db.session import init_db; init_db();"
                   "from app.agents.clarification import draft_context;"
                   f"import pathlib; t = draft_context('PAY'); pathlib.Path(r'{out}').write_text(t, encoding='utf-8');"
                   f"print('Draft written to {out.name} — review every line before copying it into project_context.yaml');"
                   "from app.mcp_client.gateway import mcp_gateway; mcp_gateway.shutdown()"], BACKEND)


# ----------------------------------------------------------------------------------- run
def _spawn(cmd: list[str], cwd: Path, env: dict | None = None) -> subprocess.Popen:
    kw: dict = {}
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
    print(f"starting: {' '.join(cmd)}  (in {cwd.name})")
    return subprocess.Popen(cmd, cwd=cwd, env=env or ENV, **kw)


def cmd_dev(only_api: bool = False, *, sample: bool = False) -> None:
    ensure_env()
    api_port = os.getenv("QAFORGE_API_PORT", "8000")
    if sample:
        init_sample_git()
    procs = [_spawn([PY, "-m", "uvicorn", "app.main:app", "--port", api_port, "--host", "127.0.0.1"], BACKEND)]
    if sample:
        sample_port = os.getenv("SAMPLE_APP_PORT", "8100")
        procs.append(_spawn([PY, "-m", "uvicorn", "app.main:app", "--port", sample_port,
                             "--host", "127.0.0.1"], SAMPLE, env={**os.environ, "PYTHONPATH": str(SAMPLE)}))
        print(f"Sample app: http://localhost:{sample_port}")
    if not only_api:
        if not (FRONTEND / "node_modules").exists() and npm_exe():
            print("Web app packages missing — running npm install once (takes a minute)…")
            run([npm(), "install"], FRONTEND)
        if (FRONTEND / "node_modules").exists():
            procs.append(_spawn([npm(), "run", "dev"], FRONTEND,
                                env={**os.environ, "NEXT_PUBLIC_API_URL": f"http://localhost:{api_port}"}))
        else:
            print("\n!! Web app NOT started: Node.js 20+ was not found. Install Node.js LTS from nodejs.org, open a NEW "
                  "terminal and run this command again.  (API docs meanwhile: http://localhost:%s/docs)" % api_port)
    print(f"\nQAForge web app: http://localhost:3000   API: http://localhost:{api_port}/docs\nPress Ctrl+C to stop.\n")
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            if p.poll() is None:
                try:
                    p.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)  # type: ignore[attr-defined]
                except Exception:
                    p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


# ------------------------------------------------------------------------------- checks
def cmd_models() -> None:
    run([PY, str(ROOT / "scripts" / "model_smoke.py")], BACKEND, check=False)


def cmd_mcp_tools() -> None:
    run([PY, "-c", "import json; from app.mcp_client.gateway import mcp_gateway;"
                   "print(json.dumps(mcp_gateway.list_tools(), indent=2)); mcp_gateway.shutdown()"], BACKEND)


def cmd_connect_check() -> None:
    run([PY, str(ROOT / "scripts" / "connect_check.py")], BACKEND, check=False)


def cmd_seed_real() -> None:
    run([PY, str(ROOT / "scripts" / "seed_real.py"), *sys.argv[2:]], ROOT, check=False)


def cmd_browsers() -> None:
    run([PY, "-m", "pip", "install", "pytest-playwright", "requests"])
    run([PY, "-m", "playwright", "install", "chromium"])
    print("\nDone. Test locally (with `dev.py demo` running in another terminal):\n"
          "  cd sample-app && python -m pytest tests --browser chromium")


def cmd_evals() -> None:
    run([PY, str(ROOT / "evals" / "run_evals.py")], BACKEND)


def cmd_test() -> None:
    run([PY, "-m", "pytest", "-q", "tests"], BACKEND, env=ENV)


def cmd_check() -> None:
    run([PY, "-m", "compileall", "-q", "backend/app", "mcp-servers", "sample-app/app"])
    cmd_test()
    run([PY, str(ROOT / "evals" / "run_evals.py")], BACKEND, env=ENV)


COMMANDS = {"setup": cmd_setup, "dev": cmd_dev, "api": lambda: cmd_dev(only_api=True), "reset": cmd_reset,
            "demo": lambda: cmd_dev(sample=True), "ingest": cmd_ingest, "models": cmd_models,
            "mcp-tools": cmd_mcp_tools, "connect-check": cmd_connect_check, "seed-real": cmd_seed_real,
            "browsers": cmd_browsers, "context-draft": cmd_context_draft, "push-sample": cmd_push_sample, "evals": cmd_evals, "test": cmd_test, "check": cmd_check}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        sys.exit(1)
    COMMANDS[sys.argv[1]]()
