"""Ingestion: pulls one workspace's knowledge through MCP (as the 'ingestion' actor), keeps the domain tables in
sync with the source systems, builds the traceability graph and indexes everything for RAG.
Run by the background sync (app/sync/service.py), by webhooks for single issues, and by `dev.py ingest` for developers."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import yaml
from sqlalchemy import select

from app.core.config import settings
from app.core.observability import span
from app.db.models import Defect, Requirement, TeamMemory
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.rag import chunking
from app.rag.graph import link
from app.rag.retriever import retriever
from app.testing import library
from app.workspaces import context as wsx

log = logging.getLogger("qaforge.ingest")
ACTOR = "ingestion"


def module_map(project: str) -> dict:
    """qaforge_map.yaml from the workspace's repository (code path -> module -> tests)."""
    root = wsx.source_dir(project)
    p = root / "qaforge_map.yaml" if root else None
    if p and p.exists():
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


def ingest_all(project: str | None = None, since_minutes: int = 0) -> dict:
    """Index a workspace. `since_minutes` > 0 fetches only the Jira issues and Confluence pages changed in that time;
    the test library and code are always listed in full but only changed content is re-indexed (content hash).

    A source that fails is reported in stats["errors"] (and the others still load), so a caller never mistakes
    'could not reach Jira' for 'nothing changed'."""
    project = project or settings.default_project
    stats: dict = {"issues": 0, "pages": 0, "test_cases": 0, "code_files": 0}
    errors: list[str] = []
    chunks: list[chunking.ChunkIn] = []

    def fetch(source: str, tool: str, args: dict, field: str) -> list:
        try:
            res = mcp_gateway.call(ACTOR, tool, args)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{source}: {type(e).__name__}: {e}"[:300])
            return []
        if isinstance(res, dict) and res.get("error"):
            errors.append(f"{source}: {res['error']}"[:300])
        return res.get(field, []) if isinstance(res, dict) else []

    since = {"updated_since_minutes": since_minutes} if since_minutes else {}
    with wsx.use(project), span("ingest_all", "workflow", project=project, incremental=bool(since_minutes)):
        # Jira stories + bugs
        issues = fetch("Jira", "jira.list_all", {"project": project, **since}, "issues")
        for issue in issues:
            chunks += sync_issue(project, issue)
        stats["issues"] = len(issues)
        # Confluence
        pages = fetch("Confluence", "confluence.search", {"query": "", **since}, "pages")
        for p in pages:
            chunks += chunking.doc_chunks(p)
            if "convention" in p["title"].lower():
                _seed_conventions(project, p)
        stats["pages"] = len(pages)
        # The test case library (QAForge's own)
        library.seed_demo(project)
        cases = library.search(project, limit=5000)
        for c in cases:
            chunks.append(chunking.testcase_chunk(c))
            if c.get("module"):
                link(project, "test_case", c["id"], "in_module", "module", c["module"])
        stats["test_cases"] = len(cases)
        # API spec
        try:
            chunks += chunking.api_chunks(mcp_gateway.call(ACTOR, "openapi.get_spec", {}))
        except Exception as e:  # noqa: BLE001
            errors.append(f"API spec: {e}"[:300])
        # Code of the workspace's repository, split by structure
        code_chunks: list[chunking.ChunkIn] = []
        if wsx.source_dir(project):
            mm = module_map(project)
            files = fetch("Code", "code.list_files", {}, "files")
            code_files = [f for f in files if re.search(r"\.(py|js|jsx|ts|tsx|html)$", f) and not f.startswith("tests/generated")]
            for f in code_files:
                content = mcp_gateway.call(ACTOR, "code.read_file", {"path": f}).get("content", "")
                module = next((m for m, cfg in (mm.get("modules") or {}).items()
                               if any(Path(f).as_posix().startswith(p) for p in cfg.get("paths", []))), "")
                code_chunks += chunking.code_chunks(f, content, module)
                if module:
                    link(project, "code", f, "in_module", "module", module)
            stats["code_files"] = len(code_files)
            # which automated tests prove which cases (@pytest.mark.case)
            tests = {f: mcp_gateway.call(ACTOR, "code.read_file", {"path": f}).get("content", "")
                     for f in files if f.endswith(".py") and re.search(r"(^|/)tests?/|(^|/)test_", f)}
            stats["automated_links"] = library.link_automation(project, tests)
        res = retriever.upsert(project, chunks)
        code_res = retriever.upsert(project, code_chunks)
        stats["upserted"] = res["upserted"] + code_res["upserted"]
        stats["embedded"] = res["embedded"] + code_res["embedded"]
        stats["code_changed"] = code_res["upserted"]
    stats["errors"] = errors
    log.info("ingestion done %s %s", project, stats)
    return stats


def ingest_issue(project: str, key: str) -> dict:
    """Incremental re-index of one issue (called by the Jira webhook)."""
    with wsx.use(project):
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
