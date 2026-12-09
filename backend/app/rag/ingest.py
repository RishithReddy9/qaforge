"""Ingestion: pulls the team's knowledge through MCP (as the 'ingestion' actor), keeps the domain tables in
sync with the source systems, builds the traceability graph and indexes everything for RAG.
Triggered by `dev.py ingest`, on startup in demo mode, and incrementally by webhooks."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import yaml
from sqlalchemy import select

from app.core.config import settings
from app.core.observability import span
from app.db.models import Defect, Requirement, TeamMemory, TestCase
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.rag import chunking
from app.rag.graph import link
from app.rag.retriever import retriever

log = logging.getLogger("qaforge.ingest")
ACTOR = "ingestion"


def _module_map() -> dict:
    p = settings.sample_app_dir / "qaforge_map.yaml"
    if p.exists():
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {}


def sync_issue(project: str, issue: dict) -> list[chunking.ChunkIn]:
    """Upsert one Jira issue into the domain tables + graph; return its chunks."""
    with session_scope() as s:
        if issue["type"] == "Story":
            r = s.scalar(select(Requirement).where(Requirement.external_id == issue["key"]))
            if r is None:
                r = Requirement(project=project, external_id=issue["key"], title=issue["summary"])
                s.add(r)
            r.title, r.description = issue["summary"], issue.get("description", "")
            r.acceptance_criteria, r.status = issue.get("acceptance_criteria", []), issue.get("status", "")
            r.module = issue.get("module", "")
        elif issue["type"] == "Bug":
            d = s.scalar(select(Defect).where(Defect.external_id == issue["key"]))
            if d is None:
                d = Defect(project=project, external_id=issue["key"], title=issue["summary"], source="human")
                s.add(d)
            d.title, d.severity = issue["summary"], issue.get("priority", "P2")
            d.status = "filed" if issue.get("status") != "Closed" else "closed"
            d.body = {"description": issue.get("description", ""), "module": issue.get("module", "")}
    kind = "requirement" if issue["type"] == "Story" else "defect"
    if issue.get("module"):
        link(project, kind, issue["key"], "in_module", "module", issue["module"])
    return [chunking.story_chunk(issue) if issue["type"] == "Story" else chunking.bug_chunk(issue)]


def ingest_all(project: str | None = None) -> dict:
    project = project or settings.default_project
    stats: dict[str, int] = {}
    chunks: list[chunking.ChunkIn] = []
    with span("ingest_all", "workflow", project=project):
        # Jira stories + bugs
        issues = mcp_gateway.call(ACTOR, "jira.list_all", {"project": project}).get("issues", [])
        for issue in issues:
            chunks += sync_issue(project, issue)
        stats["issues"] = len(issues)
        # Confluence
        pages = mcp_gateway.call(ACTOR, "confluence.search", {"query": ""}).get("pages", [])
        for p in pages:
            chunks += chunking.doc_chunks(p)
            if "convention" in p["title"].lower():
                _seed_conventions(project, p)
        stats["pages"] = len(pages)
        # TestRail cases
        cases = mcp_gateway.call(ACTOR, "testrail.search_cases", {"limit": 5000}).get("cases", [])
        with session_scope() as s:
            known = {c.external_id for c in s.scalars(select(TestCase).where(TestCase.project == project))}
            for c in cases:
                if c["id"] not in known:
                    s.add(TestCase(project=project, case_key=c["id"], external_id=c["id"], title=c["title"],
                                   module=c.get("module", ""), priority=c.get("priority", "P2"),
                                   steps=c.get("steps", []), expected=c.get("expected", ""),
                                   source="human" if c.get("source") == "human" else "ai", status="published"))
        for c in cases:
            chunks.append(chunking.testcase_chunk(c))
            if c.get("module"):
                link(project, "test_case", c["id"], "in_module", "module", c["module"])
        stats["test_cases"] = len(cases)
        # API spec
        spec = mcp_gateway.call(ACTOR, "openapi.get_spec", {})
        chunks += chunking.api_chunks(spec)
        # Code of the app under test
        mm = _module_map()
        files = mcp_gateway.call(ACTOR, "code.list_files", {}).get("files", [])
        code_files = [f for f in files if re.search(r"\.(py|js|ts|html)$", f) and not f.startswith("tests/generated")]
        for f in code_files:
            content = mcp_gateway.call(ACTOR, "code.read_file", {"path": f}).get("content", "")
            module = next((m for m, cfg in (mm.get("modules") or {}).items()
                           if any(Path(f).as_posix().startswith(p) for p in cfg.get("paths", []))), "")
            chunks += chunking.code_chunks(f, content, module)
            if module:
                link(project, "code", f, "in_module", "module", module)
        stats["code_files"] = len(code_files)
        res = retriever.upsert(project, chunks)
        stats.update(res)
    log.info("ingestion done %s", stats)
    return stats


def ingest_issue(project: str, key: str) -> dict:
    """Incremental re-index of one issue (called by the Jira webhook)."""
    issue = mcp_gateway.call(ACTOR, "jira.get_issue", {"key": key})
    if "error" in issue:
        return {"error": issue["error"]}
    return retriever.upsert(project, sync_issue(project, issue))


def _seed_conventions(project: str, page: dict) -> None:
    bullets = [l.strip("- ").strip() for l in page.get("body", "").splitlines() if l.strip().startswith("- ")]
    with session_scope() as s:
        have = {m.content for m in s.scalars(select(TeamMemory).where(TeamMemory.project == project))}
        for b in bullets:
            if b not in have:
                s.add(TeamMemory(project=project, kind="convention", content=b, source=page["id"]))
