"""Load Jira, Confluence, TestRail and CI into QAForge now (what `dev.py ingest` does, without dev.py).
Run from the QAForge folder, venv active, QAForge API STOPPED (or running: the database is SQLite and both can read, but stop it if you see 'database is locked'):

    cd <qaforge>\\backend
    set PYTHONPATH=%CD%          (PowerShell:  $env:PYTHONPATH = (Get-Location).Path)
    python ..\\..\\qaforge-realtest-kit\\qaforge_side\\ingest_now.py
Or without this file: web app > Test drive > "Load now" (it calls the same ingest).
"""
import os
from app.core.observability import setup_logging
setup_logging()
from app.core.config import settings
from app.db.session import init_db
init_db()
from app.rag.ingest import ingest_all
from app.services.ops import sync_ci
from app.mcp_client.gateway import mcp_gateway
print("project:", settings.default_project, "| llm:", settings.llm_mode, "| atlassian:", settings.atlassian_mode, "| ci:", settings.ci_mode)
print("ingest:", ingest_all(settings.default_project))
print("ci sync:", sync_ci(settings.default_project))
mcp_gateway.shutdown()
