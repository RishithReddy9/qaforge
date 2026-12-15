"""Ingestion: pulls one workspace's knowledge through MCP (as the 'ingestion' actor), keeps the domain tables in
sync with the source systems, builds the traceability graph and indexes everything for RAG.
Run by the background sync (app/sync/service.py) and by `dev.py ingest` for developers."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import yaml
from sqlalchemy import select

from app.core.observability import span
from app.db.models import Defect, Requirement, TeamMemory
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.rag import chunking
from app.rag.azure_search import SearchUnavailable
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
            d.status = "closed" if issue.get("done") or issue.get("status") == "Closed" else "filed"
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
    project = project or wsx.current()
    stats: dict = {"issues": 0, "pages": 0, "test_cases": 0, "code_files": 0}
    errors: list[str] = []
    chunks: list[chunking.ChunkIn] = []
    snapshots: set[str] = set()

    def fetch(source: str, tool: str, args: dict, field: str) -> list:
        try:
            res = mcp_gateway.call(ACTOR, tool, args)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{source}: {type(e).__name__}: {e}"[:300])
            return []
        if isinstance(res, dict) and res.get("error"):
            errors.append(f"{source}: {res['error']}"[:300])
        values = res.get(field) if isinstance(res, dict) else None
        if not isinstance(values, list):
            errors.append(f"{source}: missing {field} in the source response")
            return []
        return values

    since = {"updated_since_minutes": since_minutes} if since_minutes else {}
    with wsx.use(project), span("ingest_all", "workflow", project=project, incremental=bool(since_minutes)):
        # Jira stories + bugs
        source_errors = len(errors)
        issues = fetch("Jira", "jira.list_all", {"project": project, **since}, "issues")
        for issue in issues:
            chunks += sync_issue(project, issue)
        stats["issues"] = len(issues)
        # The Jira connector caps results at 1,000. A capped reply is not a complete snapshot.
        if not since_minutes and len(errors) == source_errors and len(issues) < 1000:
            snapshots.update(("story", "bug"))
        # Confluence
        source_errors = len(errors)
        pages = fetch("Confluence", "confluence.search", {"query": "", **since}, "pages")
        for p in pages:
            chunks += chunking.doc_chunks(p)
            if "convention" in p["title"].lower():
                _seed_conventions(project, p)
        stats["pages"] = len(pages)
        if not since_minutes and len(errors) == source_errors:
            snapshots.add("doc")
        # The test case library (QAForge's own)
        cases = library.search(project, limit=5000)
        for c in cases:
            chunks.append(chunking.testcase_chunk(c))
            if c.get("module"):
                link(project, "test_case", c["id"], "in_module", "module", c["module"])
        stats["test_cases"] = len(cases)
        if len(cases) < 5000:
            snapshots.add("test_case")
        # Code of the workspace's repository, split by structure
        if wsx.source_dir(project):
            source_errors = len(errors)
            mm = module_map(project)
            files = fetch("Code", "code.list_files", {}, "files")
            code_files = [f for f in files if re.search(r"\.(py|js|jsx|ts|tsx|html)$", f) and not f.startswith("tests/generated")]
            for f in code_files:
                response = mcp_gateway.call(ACTOR, "code.read_file", {"path": f})
                if response.get("error") or not isinstance(response.get("content"), str):
                    errors.append(f"Code: could not read {f}")
                    continue
                content = response["content"]
                module = next((m for m, cfg in (mm.get("modules") or {}).items()
                               if any(Path(f).as_posix().startswith(p) for p in cfg.get("paths", []))), "")
                chunks += chunking.code_chunks(f, content, module)
                if module:
                    link(project, "code", f, "in_module", "module", module)
            stats["code_files"] = len(code_files)
            complete_code = len(errors) == source_errors
            if complete_code:
                snapshots.add("code")
            # API specification files in the repository
            api_files = [f for f in files if re.search(r"(?i)(openapi|swagger)[^/]*\.(json|ya?ml)$", f)]
            source_errors = len(errors)
            for f in api_files[:10]:
                reply = mcp_gateway.call(ACTOR, "code.read_file", {"path": f})
                try:
                    spec = yaml.safe_load(reply.get("content", ""))
                except yaml.YAMLError:
                    spec = None
                if reply.get("error") or not isinstance(spec, dict):
                    errors.append(f"API spec: could not load {f}")
                    continue
                chunks += chunking.api_chunks(spec)
            if complete_code and len(errors) == source_errors and len(api_files) <= 10:
                snapshots.add("api")
            # which automated tests prove which cases (@pytest.mark.case)
            from app.testing.frameworks import TEST_FILE
            tests = {f: mcp_gateway.call(ACTOR, "code.read_file", {"path": f}).get("content", "") for f in files if TEST_FILE.search(f)}
            stats["automated_links"] = library.link_automation(project, tests)
        try:
            stats.update(retriever.upsert(project, chunks, replace_scopes=snapshots))
        except SearchUnavailable as error:
            errors.append(f"Azure search: {error}")
    stats["errors"] = errors
    log.info("ingestion done %s %s", project, stats)
    return stats


def _seed_conventions(project: str, page: dict) -> None:
    bullets = [l.strip("- ").strip() for l in page.get("body", "").splitlines() if l.strip().startswith("- ")]
    with session_scope() as s:
        have = {m.content for m in s.scalars(select(TeamMemory).where(TeamMemory.project == project))}
        for b in bullets:
            if b not in have:
                s.add(TeamMemory(project=project, kind="convention", content=b, source=page["id"]))
