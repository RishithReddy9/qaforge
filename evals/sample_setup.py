"""The evals run on the bundled sample project, because its answers are known. They use the test doubles for Jira and
CI and a data folder of their own, so they never read or change your workspaces. Only the scores are saved where the
app can show them."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PROJECT = "PAY"
sys.path.insert(0, str(ROOT / "backend"))


def use_own_data_folder() -> None:
    """Call before anything from `app` is imported."""
    if not os.getenv("QAFORGE_SKIP_DOTENV"):
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env", override=False)
    real = Path(os.getenv("QAFORGE_DATA_DIR") or ROOT / "data")
    work = real / "evals_work"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    from tests.support import sample_repo
    os.environ.update({"QAFORGE_DATA_DIR": str(work), "QAFORGE_SCORES_DIR": str(real), "QAFORGE_DEFAULT_PROJECT": SAMPLE_PROJECT,
                       "CODE_REPO_PATH": str(sample_repo.make(work / "sample-repo")), "JIRA_PROJECT_KEY": SAMPLE_PROJECT,
                       "CONFLUENCE_SPACE_KEY": "QA"})


def load_sample_project() -> None:
    from app.db.session import init_db
    from app.rag.ingest import ingest_all
    from app.services.ops import sync_ci
    from tests.support import doubles
    init_db()
    doubles.install()
    doubles.seed_library(SAMPLE_PROJECT)
    ingest_all(SAMPLE_PROJECT)
    sync_ci(SAMPLE_PROJECT)


def save_scores(rows: list) -> None:
    """Write EvalResult rows to the app's database (the Evals and Governance pages read them)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.config import settings
    from app.db.models import EvalResult
    folder = Path(os.getenv("QAFORGE_SCORES_DIR") or settings.data_dir)
    engine = create_engine(f"sqlite:///{folder / 'qaforge.db'}")
    EvalResult.__table__.create(engine, checkfirst=True)
    with Session(engine) as s:
        s.add_all(rows)
        s.commit()
    engine.dispose()
