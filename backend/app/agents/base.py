"""Base class for all QAForge agents: spec-driven model tier, tool allowlist, RAG scopes, budgets,
tracing and per-agent run records."""
from __future__ import annotations

import contextvars
import json
import time
from contextlib import contextmanager
from typing import Any, Iterator, Optional, Type, TypeVar

from pydantic import BaseModel

from app.agents.registry import AgentSpec, get_spec, load_prompt
from app.core.observability import current_run, current_run_id, guardrail_event, span
from app.db.base import utcnow
from app.db.models import AgentRun, AgentSetting
from app.db.session import session_scope
from app.safety.agent_limits import AgentDisabled  # noqa: F401  (re-exported: callers import it from here)
from app.guardrails.input_guards import UNTRUSTED_DATA_RULE
from app.llm.gateway import gateway
from app.mcp_client.gateway import ToolNotAllowed, mcp_gateway
from app.rag.retriever import RetrievalResult, retriever

T = TypeVar("T", bound=BaseModel)
_acc: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("agent_acc", default=None)


class StepBudgetExceeded(Exception):
    pass


class BaseAgent:
    name: str = ""

    def __init__(self, project: str):
        self.project = project
        spec = get_spec(self.name)
        if spec is None:
            raise ValueError(f"No spec for agent {self.name}")
        self.spec: AgentSpec = spec

    # ------------------------------------------------------------------------- settings
    def _check_enabled(self) -> None:
        with session_scope() as s:
            st = s.get(AgentSetting, self.name)
            if st is not None and not st.enabled:
                guardrail_event("action", "kill_switch", "blocked", {"agent": self.name})
                raise AgentDisabled(f"Agent '{self.name}' is disabled by an admin (kill switch)")

    # --------------------------------------------------------------------------- run record
    def _check_cancelled(self) -> None:
        rid = current_run_id()
        if rid:
            from app.workflows.engine import RunCancelled, is_cancelled
            if is_cancelled(rid):
                raise RunCancelled(rid)

    @contextmanager
    def agent_run(self, label: str = "") -> Iterator[dict]:
        self._check_cancelled()
        self._check_enabled()
        ctx = current_run.get()
        if ctx:
            ctx.steps += 1
            if ctx.steps > ctx.step_budget:
                guardrail_event("action", "step_budget", "blocked", {"steps": ctx.steps})
                raise StepBudgetExceeded(f"Run step budget exceeded ({ctx.steps})")
        acc = {"tokens_in": 0, "tokens_out": 0, "cost": 0.0, "output": None}
        tok = _acc.set(acc)
        with session_scope() as s:
            ar = AgentRun(run_id=current_run_id(), agent=self.name, spec_version=self.spec.version,
                          model_tier=self.spec.model_tier)
            s.add(ar)
            s.flush()
            ar_id = ar.id
        t0 = time.perf_counter()
        status, err = "ok", ""
        try:
            with span(f"agent:{self.name}{(':' + label) if label else ''}", "agent", agent=self.name,
                      version=self.spec.version):
                yield acc
        except Exception as e:
            if type(e).__name__ == "RunCancelled":
                status, err = "cancelled", ""
            else:
                status, err = "error", f"{type(e).__name__}: {e}"[:1000]
            raise
        finally:
            _acc.reset(tok)
            with session_scope() as s:
                ar = s.get(AgentRun, ar_id)
                ar.status, ar.error = status, err
                ar.tokens_in, ar.tokens_out, ar.cost_usd = acc["tokens_in"], acc["tokens_out"], acc["cost"]
                ar.latency_ms = int((time.perf_counter() - t0) * 1000)
                ar.ended_at = utcnow()
                if acc["output"] is not None:
                    ar.output = json.loads(json.dumps(acc["output"], default=str))

    # ------------------------------------------------------------------------------- LLM
    PROFILE_AGENTS = {"test_designer", "automation_engineer", "self_healing", "requirements_analyst", "failure_triage"}

    def system(self, prompt_name: Optional[str] = None, extra: str = "") -> str:
        if self.name in self.PROFILE_AGENTS:
            try:
                from app.onboarding.service import profile_block
                extra = f"{extra}\n{profile_block(self.project)}".strip()
            except Exception:  # noqa: BLE001  (profile is optional context, never a reason to fail)
                pass
        return f"{load_prompt(prompt_name or self.name)}\n\n{UNTRUSTED_DATA_RULE}\n{extra}".strip()

    def ask(self, schema: Type[T], user: str, hint: dict, *, prompt: Optional[str] = None, extra_system: str = "",
            tier: Optional[str] = None, sensitive: bool = False, max_tokens: int = 12000) -> T:
        self._check_cancelled()
        res = gateway.complete(tier=tier or self.spec.model_tier, agent=self.name, schema=schema,
                               sensitive=sensitive, inputs=hint, max_tokens=max_tokens,
                               messages=[{"role": "system", "content": self.system(prompt, extra_system)},
                                         {"role": "user", "content": user}])
        acc = _acc.get()
        if acc is not None:
            acc["tokens_in"] += res.tokens_in
            acc["tokens_out"] += res.tokens_out
            acc["cost"] += res.cost_usd
            acc["output"] = res.data.model_dump() if res.data else None
            acc["provider"] = f"{res.provider}/{res.model}"
        return res.data  # type: ignore[return-value]

    # ------------------------------------------------------------------------- tools / RAG
    def tool(self, logical: str, args: Optional[dict] = None, approval_id: Optional[str] = None) -> Any:
        self._check_cancelled()
        return mcp_gateway.call(self.name, logical, args or {}, approval_id=approval_id)

    def try_tool(self, logical: str, args: Optional[dict] = None, default: Any = None) -> Any:
        try:
            return self.tool(logical, args)
        except ToolNotAllowed:
            raise
        except Exception:
            return default

    # ------------------------------------------------------------------- real browser (MCP)
    def browser_available(self) -> bool:
        from app.core.config import settings
        return settings.playwright_mcp_enabled and any(t.startswith("browser.") for t in self.spec.mcp_tools)

    @staticmethod
    def _pw_result(res: Any) -> str:
        text = res.get("text", "") if isinstance(res, dict) else str(res)
        if "### Result" in text:
            text = text.split("### Result", 1)[1].split("\n###", 1)[0]
        return text.strip()

    def browser_open(self, url: str) -> str:
        """Navigate the real browser (Microsoft Playwright MCP) and return the accessibility snapshot."""
        self.tool("browser.browser_navigate", {"url": url})
        snap = self.tool("browser.browser_snapshot", {})
        return snap.get("text", "") if isinstance(snap, dict) else str(snap)

    def browser_eval(self, js_function: str) -> str:
        return self._pw_result(self.tool("browser.browser_evaluate", {"function": js_function}))

    def retrieve(self, query: str, scopes: Optional[list[str]] = None, k: int = 8) -> RetrievalResult:
        allowed = set(self.spec.rag_scopes)
        scopes = [s for s in (scopes or self.spec.rag_scopes) if s in allowed] or self.spec.rag_scopes
        return retriever.search(self.project, query, scopes=scopes, k=k)


def dumps(obj: Any, limit: int = 12000) -> str:
    s = json.dumps(obj, ensure_ascii=False, indent=1, default=str)
    return s if len(s) <= limit else s[:limit] + "\n…(truncated)"
