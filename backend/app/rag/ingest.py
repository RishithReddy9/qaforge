"""Ingestion: pulls one workspace's knowledge through MCP (as the 'ingestion' actor), keeps the domain tables in
sync with the source systems, builds the traceability graph and indexes everything for RAG.
Run by the background sync (app/sync/service.py), and by `dev.py ingest` for developers."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import yaml
from sqlalchemy import select

from app.core.observability import span
from app.db.base import utcnow
from app.db.models import CaseReview, Defect, Requirement, TeamMemory, TestCase
from app.db.session import session_scope
from app.mcp_client.gateway import mcp_gateway
from app.services import assignments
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


def module_of_test(project: str, test: str) -> str:
    """The module the repository's qaforge_map.yaml puts this test in; '' when it does not say."""
    name = test.split("[")[0].split("::")[-1]
    for module, info in (module_map(project).get("modules") or {}).items():
        if name in ((info or {}).get("tests") or []):
            return module
    return ""


_NOT_SPECS = ("package.json", "package-lock.json", "tsconfig.json", "composer.lock", "pnpm-lock.yaml", "docker-compose.yml")


def _may_be_api_spec(path: str) -> bool:
    """Worth opening: a YAML or JSON file that could be an OpenAPI description (the content decides)."""
    name = path.rsplit("/", 1)[-1].lower()
    return name.endswith((".yaml", ".yml", ".json")) and name not in _NOT_SPECS and not path.startswith(".github/")


def _what_changed(r: Requirement, issue: dict) -> str:
    """What changed in a way that can make a test case wrong; '' for nothing (spacing and status do not count)."""
    def words(text) -> str:
        return " ".join(str(text or "").split())

    def criteria(items) -> list:
        return [words(a.get("text")) for a in items or []]

    changed = [name for name, differs in (
        ("title", words(r.title) != words(issue["summary"])),
        ("description", words(r.description) != words(issue.get("description"))),
        ("acceptance criteria", criteria(r.acceptance_criteria) != criteria(issue.get("acceptance_criteria")))) if differs]
    return " and ".join(changed)


def _flag_cases(s, project: str, requirement_id: str, reason: str) -> None:
    for case_id in s.scalars(select(TestCase.id).where(TestCase.project == project, TestCase.requirement_id == requirement_id,
                                                       TestCase.status == "published")):
        s.merge(CaseReview(case_id=case_id, project=project, reason=reason[:200], flagged_at=utcnow()))


def sync_issue(project: str, issue: dict, fixed: list[str] | None = None) -> list[chunking.ChunkIn]:
    """Upsert one Jira issue into the domain tables + graph; return its chunks.
    A bug that was open at the last sync and is done now is added to `fixed`."""
    with session_scope() as s:
        if issue["type"] == "Story":
            r = s.scalar(select(Requirement).where(Requirement.external_id == issue["key"]))
            if r is None:
                r = Requirement(project=project, external_id=issue["key"], title=issue["summary"])
                s.add(r)
            elif what := _what_changed(r, issue):
                _flag_cases(s, project, r.id, f"The story's {what} changed")
            r.title, r.description = issue["summary"], issue.get("description", "")
            r.acceptance_criteria, r.status = issue.get("acceptance_criteria", []), issue.get("status", "")
            r.module = issue.get("module", "")
        elif issue["type"] == "Bug":
            d = s.scalar(select(Defect).where(Defect.external_id == issue["key"]))
            if d is None:
                d = Defect(project=project, external_id=issue["key"], title=issue["summary"], source="human")
                s.add(d)
            d.title, d.severity = issue["summary"], issue.get("priority", "P2")
            status = "closed" if issue.get("done") else "filed"
            if fixed is not None and d.status == "filed" and status == "closed":
                fixed.append(issue["key"])
            d.status = status
            d.body = {"description": issue.get("description", ""), "module": issue.get("module", "")}
    if issue["type"] == "Story":
        assignments.from_jira(project, issue)
    kind = "requirement" if issue["type"] == "Story" else "defect"
    if issue.get("module"):
        link(project, kind, issue["key"], "in_module", "module", issue["module"])
    return [chunking.story_chunk(issue) if issue["type"] == "Story" else chunking.bug_chunk(issue)]


def ingest_all(project: str | None = None, since_minutes: int = 0) -> dict:
    """Index a workspace. `since_minutes` > 0 fetches only the Jira issues and Confluence pages changed in that time;
    the test library and code are always listed in full but only changed content is re-indexed (content hash).

    A source that fails is reported in stats["errors"] (and the others still load), so a caller never mistakes
    'could not reach Jira' for 'nothing changed'."""
    if project is None:                      # the developer shortcut (dev.py ingest): every workspace
        from app.workspaces import service as workspaces
        return {key: ingest_all(key, since_minutes) for key in workspaces.all_keys()}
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
        stats["fixed_bugs"] = []
        for issue in issues:
            chunks += sync_issue(project, issue, stats["fixed_bugs"])
        stats["issues"] = len(issues)
        # Confluence
        pages = fetch("Confluence", "confluence.search", {"query": "", **since}, "pages")
        for p in pages:
            chunks += chunking.doc_chunks(p)
            if "convention" in p["title"].lower():
                _seed_conventions(project, p)
        stats["pages"] = len(pages)
        # The test case library (QAForge's own)
        cases = library.search(project, limit=5000)
        for c in cases:
            chunks.append(chunking.testcase_chunk(c))
            if c.get("module"):
                link(project, "test_case", c["id"], "in_module", "module", c["module"])
        stats["test_cases"] = len(cases)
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
            api = []
            for f in [f for f in files if _may_be_api_spec(f)][:200]:
                api += chunking.api_chunks(f, mcp_gateway.call(ACTOR, "code.read_file", {"path": f}).get("content", ""))
            stats["api_endpoints"] = len(api)
            code_chunks += api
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


def _seed_conventions(project: str, page: dict) -> None:
    bullets = [l.strip("- ").strip() for l in page.get("body", "").splitlines() if l.strip().startswith("- ")]
    with session_scope() as s:
        have = {m.content for m in s.scalars(select(TeamMemory).where(TeamMemory.project == project))}
        for b in bullets:
            if b not in have:
                s.add(TeamMemory(project=project, kind="convention", content=b, source=page["id"]))
