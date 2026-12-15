"""Offline DeepEval: the golden-set runs, from the eval suite (CLI / CI) and on demand from the Evals page.

Suite runs are stored by evals/run_evals.py in eval_results; the per-case rows travel in the details of the
`deepeval.error_rate_max` row. They gate releases.

On-demand runs (DeepEvalRun) are started by an admin. They run evals/run_evals.py --suite deepeval in a separate
process with its OWN throw-away data folder: the synthetic fixture uses the workspace key PAY and the Jira/CI test
doubles, and neither may touch the live database or a real workspace. They are diagnostics and never gate a release.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path
from typing import Optional

from sqlalchemy import select

from app.core.config import ROOT_DIR, settings
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import DeepEvalRun, EvalResult
from app.db.session import session_scope
from app.evaluation.metrics import summarize, thresholds

log = logging.getLogger("qaforge.evaluation")

TIMEOUT_S = int(os.getenv("DEEPEVAL_RUN_TIMEOUT_S", "2700"))      # the CI eval job allows 45 minutes
_lock = threading.Lock()
_active: Optional[str] = None          # id of the run this process is executing (one at a time)


class RunRefused(Exception):
    pass


def _status(row: DeepEvalRun) -> str:
    # a run left "running" by a previous API process (restart, crash) is not running any more
    return "interrupted" if row.status == "running" and row.id != _active else row.status


def _view(rows: list[dict], scores: dict, meta: dict, thr: dict) -> dict:
    return {"metrics": summarize(rows, thr), "scores": scores, "rows": rows,
            "golden_version": (meta or {}).get("golden_version"), "models": (meta or {}).get("models")}


def _suite_rows(limit: int) -> list[EvalResult]:
    with session_scope() as s:
        rows = list(s.scalars(select(EvalResult).where(EvalResult.metric == "deepeval.error_rate_max")
                              .order_by(EvalResult.ts.desc(), EvalResult.id.desc()).limit(limit)))
        s.expunge_all()
    return rows


def _suite_scores(ts) -> dict:
    """The deepeval.* values stored by the same suite run: run_evals.py writes all rows of a run within moments."""
    with session_scope() as s:
        rows = s.scalars(select(EvalResult).where(EvalResult.metric.like("deepeval.%"), EvalResult.ts >= ts - timedelta(seconds=10),
                                                  EvalResult.ts <= ts + timedelta(seconds=10)).order_by(EvalResult.ts.asc()))
        return {r.metric: r.value for r in rows}


def _suite_status(rows: list[dict], judge_ok: bool, thr: dict) -> str:
    """A suite run passes only when the judge worked (error rate row) AND every DeepEval metric meets its threshold."""
    if not rows:
        return "missing"
    return "passed" if judge_ok and all(m["passed"] for m in summarize(rows, thr)) else "failed"


def history(limit: int = 20) -> list[dict]:
    """Suite runs and on-demand runs, newest first, without the per-case rows."""
    out, thr = [], thresholds()
    for r in _suite_rows(limit):
        d = r.details or {}
        rows = d.get("_details.deepeval", {}).get("rows", [])
        out.append({"id": r.id, "kind": "suite", "status": _suite_status(rows, r.passed, thr),
                    "ts": r.ts.isoformat(), "started_by": "eval suite", "cases": len({x["case"] for x in rows}),
                    "golden_version": d.get("_meta", {}).get("golden_version"), "gates_release": True})
    with session_scope() as s:
        for r in s.scalars(select(DeepEvalRun).order_by(DeepEvalRun.started_at.desc()).limit(limit)):
            out.append({"id": r.id, "kind": "on_demand", "status": _status(r), "ts": r.started_at.isoformat(),
                        "finished_at": r.finished_at.isoformat() if r.finished_at else None, "started_by": r.started_by,
                        "cases": len({x["case"] for x in (r.rows or [])}),
                        "golden_version": (r.meta or {}).get("golden_version"), "gates_release": False})
    out.sort(key=lambda x: x["ts"], reverse=True)
    return out[:limit]


def get(run_id: str) -> Optional[dict]:
    thr = thresholds()
    if run_id.startswith("der_"):
        with session_scope() as s:
            r = s.get(DeepEvalRun, run_id)
            if r is None:
                return None
            return {"id": r.id, "kind": "on_demand", "status": _status(r), "ts": r.started_at.isoformat(),
                    "finished_at": r.finished_at.isoformat() if r.finished_at else None, "started_by": r.started_by,
                    "error": r.error, "gates_release": False, **_view(r.rows or [], r.scores or {}, r.meta or {}, thr)}
    with session_scope() as s:
        r = s.get(EvalResult, run_id)
        if r is None or r.metric != "deepeval.error_rate_max":
            return None
        d, ts, passed = r.details or {}, r.ts, r.passed
    rows = d.get("_details.deepeval", {}).get("rows", [])
    return {"id": run_id, "kind": "suite", "status": _suite_status(rows, passed, thr),
            "ts": ts.isoformat(), "started_by": "eval suite", "error": "", "gates_release": True,
            **_view(rows, {k.split('.', 1)[1]: v for k, v in _suite_scores(ts).items()}, d.get("_meta", {}), thr)}


def latest() -> Optional[dict]:
    runs = history(1)
    return get(runs[0]["id"]) if runs else None


def baseline() -> dict[str, float]:
    """Latest gate (suite) value per DeepEval metric: the bar online scores are compared with."""
    rows = _suite_rows(1)
    if not rows:
        return {}
    return {k.split(".", 1)[1]: v for k, v in _suite_scores(rows[0].ts).items() if not k.endswith("_max")}


# ------------------------------------------------------------------------------------------ on-demand runs
def start(user: str) -> dict:
    global _active
    with _lock:
        if _active is not None:
            raise RunRefused("A DeepEval run is already in progress. Wait for it to finish.")
        for path in (ROOT_DIR / "evals" / "run_evals.py", ROOT_DIR / "evals" / "demo_data.py"):
            if not path.exists():
                raise RunRefused(f"This installation has no {path.relative_to(ROOT_DIR).as_posix()}, so it cannot run evals.")
        with session_scope() as s:
            row = DeepEvalRun(started_by=user, status="running")
            s.add(row)
            s.flush()
            run_id = row.id
        _active = run_id
    audit(user, "deepeval_run_started", run_id, {})
    threading.Thread(target=_execute, args=(run_id,), name=f"deepeval-{run_id}", daemon=True).start()
    return {"id": run_id, "status": "running"}


def _env(data_dir: Path) -> dict:
    env = {**os.environ, "QAFORGE_DATA_DIR": str(data_dir), "PYTHONUTF8": "1", "DEEPEVAL_TELEMETRY_OPT_OUT": "YES",
           "EVAL_PROJECT": os.getenv("EVAL_PROJECT", "PAY")}
    env.pop("QAFORGE_SKIP_DOTENV", None)        # the run needs the model keys from .env, like `dev.py evals`
    return env


def _prepare(data_dir: Path) -> None:
    """A fresh data folder, with the saved connection settings (model endpoints/keys set on the Setup page) and the
    key that decrypts them, so the run uses the same models as the app."""
    data_dir.mkdir(parents=True, exist_ok=True)
    for name in ("connections.json", "secret.key"):
        src = settings.data_dir / name
        if src.exists():
            shutil.copy2(src, data_dir / name)


def _tail(text: str, n: int = 3000) -> str:
    """The end of the run's output, with secrets redacted (it is shown on the Evals page)."""
    from app.guardrails.input_guards import redactor
    try:
        return redactor.redact((text or "")[-n:], azure=False).text
    except Exception:  # noqa: BLE001  (never show unredacted output)
        return "(output withheld: it could not be screened for secrets; see the API log)"


def _step(cmd: list[str], cwd: Path, env: dict, budget: float) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=max(60, budget))


def _execute(run_id: str) -> None:
    global _active
    data_dir = settings.data_dir / "eval-runs" / run_id
    out_file = data_dir / "deepeval.json"
    status, error, payload = "error", "", {}
    started = utcnow()
    try:
        _prepare(data_dir)
        env = _env(data_dir)
        seed = _step([sys.executable, str(ROOT_DIR / "evals" / "demo_data.py")], ROOT_DIR, env, TIMEOUT_S)
        if seed.returncode != 0:
            raise RuntimeError("Loading the synthetic eval data failed:\n" + _tail(seed.stdout + seed.stderr))
        left = TIMEOUT_S - (utcnow() - started).total_seconds()
        run = _step([sys.executable, str(ROOT_DIR / "evals" / "run_evals.py"), "--suite", "deepeval", "--json-out", str(out_file)],
                    ROOT_DIR / "backend", env, left)
        if not out_file.exists():
            raise RuntimeError("The DeepEval run produced no results:\n" + _tail(run.stdout + run.stderr))
        payload = json.loads(out_file.read_text(encoding="utf-8"))
        failed_steps = payload.get("errors") or []
        status = "passed" if run.returncode == 0 and not payload.get("failed") else "failed"
        if failed_steps:
            # run_evals prints "!! <step> failed: <reason>" for each; the rest of the output is mostly log noise
            why = [line for line in (run.stdout + run.stderr).splitlines() if line.startswith("!! ")]
            error = "Steps that failed: " + ", ".join(failed_steps) + "\n" + _tail("\n".join(why) or run.stdout, 1500)
    except subprocess.TimeoutExpired:
        error = f"The run did not finish within {TIMEOUT_S // 60} minutes."
    except Exception as e:  # noqa: BLE001
        error = str(e)[:4000]
        log.warning("DeepEval run %s failed: %s", run_id, e)
    finally:
        deepeval = payload.get("deepeval") or {}
        scores = {k.split(".", 1)[1]: v for k, v in (payload.get("results") or {}).items() if k.startswith("deepeval.")}
        with session_scope() as s:
            if row := s.get(DeepEvalRun, run_id):
                row.status, row.finished_at, row.error = status, utcnow(), error
                row.rows, row.scores = deepeval.get("rows", []), scores
                row.meta = {**(payload.get("meta") or {}), "cases": deepeval.get("cases", 0)}
        audit("system", "deepeval_run_finished", run_id, {"status": status})
        shutil.rmtree(data_dir, ignore_errors=True)
        with _lock:
            _active = None
