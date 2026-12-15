"""QAForge MCP gateway (PDF 7.1 + section 9 action guardrails).

* One registry of MCP servers (servers.yaml); stdio servers are started on demand and kept alive.
* Agents call LOGICAL tools ("jira.get_issue"). The gateway enforces, in order:
    1. kill switch for the agent,  2. per-agent tool allowlist (agent spec `mcp_tools`),
    3. approval for write tools (`approval_required`), 4. audit + trace of every call.
* Tool output is returned as data; agents wrap it as <untrusted_data> before giving it to a model.
* Every call carries the active workspace's mapping (`ws_context`), so one server process serves all workspaces.
"""
from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import os
import sys
import threading
from concurrent.futures import Future
from contextlib import AsyncExitStack
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import yaml

from app.core.config import ROOT_DIR, insecure_tls, settings
from app.core.observability import audit, guardrail_event, span
from app.mcp_client import approvals

log = logging.getLogger("qaforge.mcp")
# QAFORGE_SERVERS_FILE: another registry, e.g. one pointing at the simulators in backend/tests/doubles for offline evals
REGISTRY_FILE = Path(os.getenv("QAFORGE_SERVERS_FILE") or Path(__file__).with_name("servers.yaml"))


class ToolNotAllowed(Exception):
    pass


class ApprovalRequired(Exception):
    pass


class ToolError(Exception):
    pass


# System actors that are not LLM agents (ingestion jobs, the REST API)
SYSTEM_ALLOWLISTS = {
    "ingestion": ["jira.list_all", "jira.get_issue", "jira.search", "confluence.search", "confluence.get_page",
                  "code.list_files", "code.read_file", "ci.list_runs",
                  "ci.get_run", "ci.get_coverage"],
    "api": ["jira.get_issue", "jira.search", "ci.list_runs", "ci.get_run", "ci.get_test_evidence", "ci.get_coverage",
            "code.recent_commits", "code.get_diff"],
    "connect_check": ["jira.search", "confluence.search", "ci.list_runs",
                      "browser.browser_navigate", "browser.browser_snapshot", "browser.browser_close"],
    "evals": ["jira.get_issue", "jira.search", "ci.list_runs", "ci.get_test_evidence", "ci.get_test_history",
              "code.search", "code.read_file", "code.get_diff"],
}


@lru_cache(maxsize=1)
def registry() -> dict:
    with open(REGISTRY_FILE, encoding="utf-8") as f:
        return yaml.safe_load(f)


def _enabled(cfg: dict) -> bool:
    cond = cfg.get("enabled_if")
    if not cond:
        return True
    # "VAR==a" / "VAR!=a" ; several values with | ("X!=a|b" = none of them)
    if "!=" in cond:
        var, val = cond.split("!=")
        return os.getenv(var.strip(), "").lower() not in {v.strip().lower() for v in val.split("|")}
    var, val = cond.split("==")
    return os.getenv(var.strip(), "").lower() in {v.strip().lower() for v in val.split("|")}


def resolve(logical: str) -> tuple[str, str]:
    """Logical tool → (server name, real tool name)."""
    ns, _, name = logical.partition(".")
    for sname, cfg in registry()["servers"].items():
        if not _enabled(cfg) or ns not in cfg.get("namespaces", []):
            continue
        if cfg.get("tool_map"):
            real = cfg["tool_map"].get(logical)
            if not real:
                raise ToolError(f"{logical} has no mapping on server {sname}")
            return sname, real
        if cfg.get("passthrough"):
            return sname, name
        return sname, logical.replace(".", "_")
    raise ToolError(f"No enabled MCP server provides namespace '{ns}'")


def is_write(logical: str) -> bool:
    r = registry()
    return logical in r.get("approval_required", []) or logical in r.get("auto_allowed_writes", [])


def needs_approval(logical: str) -> bool:
    return logical in registry().get("approval_required", [])


# --------------------------------------------------------------------------- server workers
class _ServerWorker:
    """Owns one MCP client session inside the gateway's event loop. All calls go through a queue so the
    session's async context is entered and exited in the same task (required by anyio)."""

    def __init__(self, name: str, cfg: dict):
        self.name, self.cfg = name, cfg
        self.queue: asyncio.Queue = asyncio.Queue()
        self.ready = asyncio.Event()
        self.error: Optional[BaseException] = None
        self.tools: list[str] = []
        self.ws_tools: set[str] = set()      # tools that accept the workspace mapping
        self.task = asyncio.create_task(self._run())

    async def _connect(self, stack: AsyncExitStack):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        if self.cfg.get("transport", "stdio") == "stdio":
            cmd = self.cfg["command"]
            if cmd == "python":
                cmd = sys.executable
            elif cmd in ("npx", "npm", "node"):
                import shutil
                cmd = shutil.which(cmd) or shutil.which(cmd + ".cmd") or cmd   # npx.cmd on Windows
            args = self.cfg.get("args", [])
            if self.cfg.get("args_env") and os.getenv(self.cfg["args_env"]):
                args = os.getenv(self.cfg["args_env"], "").split()
            env = {**os.environ, "QAFORGE_DATA_DIR": str(settings.data_dir), "PYTHONIOENCODING": "utf-8"}
            if insecure_tls() and self.name == "playwright":
                env["PLAYWRIGHT_MCP_IGNORE_HTTPS_ERRORS"] = "true"
                env["NODE_TLS_REJECT_UNAUTHORIZED"] = "0"
            params = StdioServerParameters(command=cmd, args=args, env=env, cwd=str(ROOT_DIR))
            read, write = await stack.enter_async_context(stdio_client(params))
        else:
            from mcp.client.streamable_http import streamable_http_client
            try:
                from mcp.client.streamable_http import create_mcp_http_client
            except ImportError:  # pragma: no cover
                from mcp.shared._httpx_utils import create_mcp_http_client
            url = os.getenv(self.cfg.get("url_env", ""), "") or self.cfg.get("url", "")
            token = os.getenv(self.cfg.get("token_env", ""), "")
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            if insecure_tls():
                from mcp.shared import _httpx_utils

                http = _httpx_utils.httpx2 if hasattr(_httpx_utils, "httpx2") else _httpx_utils.httpx
                client = http.AsyncClient(headers=headers, timeout=http.Timeout(30, read=300), verify=False)
                await stack.enter_async_context(client)
            else:
                client = create_mcp_http_client(headers=headers)
            streams = await stack.enter_async_context(streamable_http_client(url, http_client=client))
            read, write = streams[0], streams[1]
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        return session

    async def _run(self) -> None:
        try:
            async with AsyncExitStack() as stack:
                session = await self._connect(stack)
                listed = (await session.list_tools()).tools
                self.tools = [t.name for t in listed]
                self.ws_tools = {t.name for t in listed
                                 if "ws_context" in ((getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}).get("properties") or {})}
                self.ready.set()
                while True:
                    item = await self.queue.get()
                    if item is None:
                        break
                    tool, args, fut = item
                    try:
                        res = await session.call_tool(tool, args)
                        fut.set_result(res)
                    except BaseException as e:  # noqa: BLE001
                        fut.set_exception(e)
        except BaseException as e:  # noqa: BLE001
            self.error = e
            self.ready.set()
            log.error("MCP server %s failed: %s", self.name, e)

    async def call(self, tool: str, args: dict, timeout: float, mapping: Optional[dict] = None) -> Any:
        await asyncio.wait_for(self.ready.wait(), timeout=timeout)
        if self.error:
            raise ToolError(f"MCP server '{self.name}' is unavailable: {self.error}")
        if mapping is not None and tool in self.ws_tools:
            args = {**args, "ws_context": mapping}
        fut = asyncio.get_running_loop().create_future()
        await self.queue.put((tool, args, fut))
        return await asyncio.wait_for(fut, timeout=timeout)


class MCPGateway:
    def __init__(self) -> None:
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._workers: dict[str, _ServerWorker] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------------ loop mgmt
    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(target=self._loop.run_forever, name="mcp-gateway", daemon=True)
                self._thread.start()
            return self._loop

    def _submit(self, coro) -> Future:
        return asyncio.run_coroutine_threadsafe(coro, self._ensure_loop())

    async def _worker(self, name: str) -> _ServerWorker:
        w = self._workers.get(name)
        if w is None or w.error is not None or w.task.done():
            w = _ServerWorker(name, registry()["servers"][name])
            self._workers[name] = w
        return w

    # --------------------------------------------------------------------------- policy
    def allowed_tools(self, actor: str) -> list[str]:
        if actor in SYSTEM_ALLOWLISTS:
            return SYSTEM_ALLOWLISTS[actor]
        from app.agents.registry import get_spec
        spec = get_spec(actor)
        return spec.mcp_tools if spec else []

    def check_policy(self, actor: str, logical: str, approval_id: Optional[str]) -> None:
        from app.db.models import AgentSetting, Approval, WorkflowRun
        from app.db.session import session_scope
        from app.workspaces.context import active_key

        with session_scope() as s:
            st = s.get(AgentSetting, actor)
            if st is not None and not st.enabled:
                guardrail_event("action", "kill_switch", "blocked", {"agent": actor, "tool": logical})
                raise ToolNotAllowed(f"Agent '{actor}' is disabled (kill switch)")
        if not any(fnmatch.fnmatch(logical, pat) for pat in self.allowed_tools(actor)):
            guardrail_event("action", "tool_allowlist", "blocked", {"agent": actor, "tool": logical})
            audit(actor, "tool_blocked", logical, {"reason": "not in allowlist"})
            raise ToolNotAllowed(f"Agent '{actor}' is not allowed to call '{logical}'")
        if needs_approval(logical):
            if not approval_id:
                guardrail_event("action", "write_approval", "blocked", {"agent": actor, "tool": logical})
                raise ApprovalRequired(f"'{logical}' is a write action and needs a human approval")
            with session_scope() as s:
                a = s.get(Approval, approval_id)
                ok = a is not None and a.status == "approved" and (
                    logical in (a.payload or {}).get("tools", []))
                run = s.get(WorkflowRun, a.run_id) if a is not None else None
                if run is not None and run.project != active_key():
                    ok = False          # an approval given in one workspace authorises nothing in another
                payload, decision = (a.payload, a.decision) if a is not None else ({}, {})
            why = approvals.problem(approval_id, logical, payload, decision) if ok else "it does not name this action"
            if why:
                guardrail_event("action", "write_approval", "blocked", {"tool": logical, "approval": approval_id, "reason": why})
                raise ApprovalRequired(f"Approval {approval_id} does not authorise '{logical}': {why}")

    # ---------------------------------------------------------------------------- calls
    def call(self, actor: str, logical: str, args: Optional[dict] = None, approval_id: Optional[str] = None,
             timeout: float = 60) -> Any:
        from app.workspaces.context import mapping as workspace_mapping

        args = dict(args or {})
        args.pop("ws_context", None)                      # only the gateway decides which workspace a call is for
        self.check_policy(actor, logical, approval_id)
        server, real = resolve(logical)
        ws_map = workspace_mapping()
        run_id = args.get("run_id")
        if logical.startswith("ci.") and isinstance(run_id, str) and run_id.startswith(f"{ws_map['key']}/"):
            args["run_id"] = run_id.split("/", 1)[1]      # stored with a workspace prefix when two repos share a run id
        if needs_approval(logical) and not approvals.consume(approval_id, logical):
            raise ApprovalRequired(f"Approval {approval_id} has already been used for '{logical}'")
        data: Any = None
        try:
            with span(logical, "tool", agent=actor, server=server, write=is_write(logical), workspace=ws_map["key"]) as sp:
                fut = self._submit(self._acall(server, real, args, timeout, ws_map))
                res = fut.result(timeout=timeout + 15)
                data = _parse_result(res)
                sp["ok"] = not (isinstance(data, dict) and data.get("error"))
                if not sp["ok"]:
                    raise _ReturnedError(_clean(str(data.get("error"))[:400]))     # so the trace shows an error
        except _ReturnedError:
            pass
        if is_write(logical) or (isinstance(data, dict) and data.get("error")):
            audit(actor, "tool_call", logical, {"args": _clean(_short(args)), "result": _clean(_short(data)),
                                                "approval": approval_id, "workspace": ws_map["key"]})
        return data

    async def _acall(self, server: str, tool: str, args: dict, timeout: float, mapping: dict) -> Any:
        w = await self._worker(server)
        return await w.call(tool, args, timeout, mapping)

    def list_tools(self) -> dict[str, list[str]]:
        async def _all():
            out = {}
            for name, cfg in registry()["servers"].items():
                if not _enabled(cfg):
                    continue
                w = await self._worker(name)
                try:
                    await asyncio.wait_for(w.ready.wait(), timeout=60)
                except asyncio.TimeoutError:
                    out[name] = ["<timeout>"]
                    continue
                out[name] = [f"<error: {w.error}>"] if w.error else w.tools
            return out
        return self._submit(_all()).result(timeout=180)

    def reset(self) -> None:
        """Stop the MCP server processes so the next call starts them with the current environment
        (used after the Connections page changes a setting). The event loop keeps running."""
        if not self._loop:
            return

        async def _stop():
            ws = list(self._workers.values())
            self._workers.clear()
            for w in ws:
                await w.queue.put(None)
            await asyncio.sleep(0.2)
        try:
            self._submit(_stop()).result(timeout=10)
        except Exception:  # noqa: BLE001
            pass

    def shutdown(self) -> None:
        if not self._loop:
            return

        async def _stop():
            for w in self._workers.values():
                await w.queue.put(None)
            await asyncio.sleep(0.2)
        try:
            self._submit(_stop()).result(timeout=10)
        except Exception:
            pass
        self._loop.call_soon_threadsafe(self._loop.stop)


def _parse_result(res: Any) -> Any:
    is_error = getattr(res, "isError", None) or getattr(res, "is_error", False)
    structured = getattr(res, "structuredContent", None) or getattr(res, "structured_content", None)
    texts = [c.text for c in getattr(res, "content", []) if getattr(c, "text", None) is not None]
    if structured and not texts:
        data: Any = structured
    else:
        raw = "\n".join(texts)
        try:
            data = json.loads(raw) if raw else (structured or {})
        except json.JSONDecodeError:
            data = {"text": raw}
    if is_error:
        raise ToolError(_clean(str(data)[:500]))
    return data


class _ReturnedError(Exception):
    """A tool answered with an error field: raised inside the span only, to mark it failed."""


def _clean(v: Any) -> str:
    """Redact secrets and personal data before a tool input, result or error text is stored or exported."""
    from app.guardrails.input_guards import redactor
    return redactor.redact(v if isinstance(v, str) else json.dumps(v, default=str, ensure_ascii=False), azure=False).text


def _short(v: Any, n: int = 600) -> Any:
    s = json.dumps(v, default=str, ensure_ascii=False)
    return v if len(s) <= n else s[:n] + "…"


mcp_gateway = MCPGateway()
