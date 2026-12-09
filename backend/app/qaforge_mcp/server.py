"""QAForge published as an MCP server (PDF 7.1 'works in both directions').

Developers' IDE assistants (Claude Code, Copilot, Cursor…) can ask QAForge for tests before opening a PR,
triage a failure, or ask the QA knowledge base. Talks to the running QAForge API.

Claude Code:  the repo's .mcp.json registers it; or
    claude mcp add qaforge -- python backend/app/qaforge_mcp/server.py
"""
from __future__ import annotations

import os
import time

import httpx
from mcp.server.mcpserver import MCPServer

API = os.getenv("QAFORGE_API_URL", f"http://localhost:{os.getenv('QAFORGE_API_PORT', '8000')}")
app = MCPServer("qaforge")


def _headers() -> dict:
    """With sign-in on, the IDE plugin proves itself with a service token (QAFORGE_API_TOKEN, same value as on the server)."""
    t = os.getenv("QAFORGE_API_TOKEN", "")
    return {"Authorization": f"Bearer {t}", "X-QAForge-User": os.getenv("QAFORGE_USER", "ide-plugin")} if t else {}


def _get(path: str) -> dict:
    return httpx.get(f"{API}{path}", headers=_headers(), timeout=60).json()


def _post(path: str, body: dict | None = None) -> dict:
    return httpx.post(f"{API}{path}", json=body or {}, headers=_headers(), timeout=120).json()


def _wait(run_id: str, until: tuple[str, ...] = ("waiting_approval", "completed", "failed"), timeout_s: int = 600) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        r = _get(f"/api/runs/{run_id}")
        if r["run"]["status"] in until:
            return r
        time.sleep(2)
    return _get(f"/api/runs/{run_id}")


@app.tool()
def generate_tests(story_key: str) -> dict:
    """Start QAForge's story → test cases workflow and return the analysis (questions, mismatches) or the draft
    cases, whichever human gate it reaches first. Nothing is published without a tester's approval in QAForge."""
    run_id = _post(f"/api/stories/{story_key}/generate", {"user": "ide-assistant"})["run_id"]
    r = _wait(run_id)
    pending = [a for a in r["approvals"] if a["status"] == "pending"]
    return {"run_id": run_id, "status": r["run"]["status"], "step": r["run"]["current_step"],
            "pending_gate": pending[0]["gate"] if pending else None,
            "questions": pending[0]["payload"].get("questions") if pending and pending[0]["gate"] == "clarify" else None,
            "mismatches": pending[0]["payload"].get("mismatches") if pending and pending[0]["gate"] == "clarify" else None,
            "draft_cases": [{k: c[k] for k in ("case_key", "title", "technique", "priority", "expected")} for c in r["cases"]],
            "review_url": f"http://localhost:3000/runs/{run_id}"}


@app.tool()
def triage_failure(ci_run_id: str, test: str) -> dict:
    """Classify a failed CI test (product bug / flaky / script-locator / environment) with confidence and explanation."""
    run_id = _post("/api/ci/triage", {"ci_run_id": ci_run_id, "test": test, "user": "ide-assistant"})["run_ids"][0]
    r = _wait(run_id)
    f = r["failures"][0] if r["failures"] else {}
    return {"run_id": run_id, "category": f.get("category"), "confidence": f.get("confidence"),
            "explanation": f.get("explanation"), "action": f.get("action"), "status": r["run"]["status"]}


@app.tool()
def ask_qa(question: str) -> dict:
    """Ask the QA knowledge base (stories, bugs, test cases, docs, API spec, code). Answers include citations."""
    return _post("/api/ask", {"question": question})


@app.tool()
def release_readiness() -> dict:
    """Current release readiness score with reasons."""
    return _post("/api/insights/report")


if __name__ == "__main__":
    app.run()
