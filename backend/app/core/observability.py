"""Tracing, audit and guardrail events.

Every workflow run produces a tree of spans (workflow → agent → llm / tool / retrieval / guardrail / gate).
Spans are stored in SQLite for Operations → Observability and, when APPLICATIONINSIGHTS_CONNECTION_STRING is set,
sent to Azure Application Insights through OpenTelemetry.
"""
from __future__ import annotations

import contextvars
import json
import os
import logging
from logging.handlers import RotatingFileHandler
import sys
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator, Optional

from app.core.config import settings
from app.core.redaction import clean
from app.db.base import new_id, utcnow

# ------------------------------------------------------------------------------- logging
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        ctx = current_run.get()
        if ctx:
            payload["run_id"] = ctx.run_id
        for key in ("request_id", "user", "workspace", "status", "ms"):     # set by the request log
            if (value := record.__dict__.get(key)) is not None:
                payload[key] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def setup_logging() -> None:
    root = logging.getLogger()
    if any(getattr(h, "_qaforge", False) for h in root.handlers):
        return
    h = logging.StreamHandler(sys.stdout)
    h.setFormatter(JsonFormatter())
    h._qaforge = True  # type: ignore[attr-defined]
    root.addHandler(h)
    try:                                                     # the same lines in a file that rotates: 5 x 5 MB
        folder = settings.data_dir / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        f = RotatingFileHandler(folder / "qaforge.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
        f.setFormatter(JsonFormatter())
        f._qaforge = True  # type: ignore[attr-defined]
        root.addHandler(f)
    except OSError as e:
        root.warning("could not write the log file: %s", e)
    root.setLevel(settings.log_level)
    # these write whole URLs, query strings included
    for noisy in ("httpx", "httpcore", "httpx2", "httpcore2", "openai", "mcp", "uvicorn.access"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


log = logging.getLogger("qaforge")


# --------------------------------------------------------------------------- run context
@dataclass
class RunContext:
    run_id: str
    project: str
    workflow: str = ""
    user: str = "system"
    tokens_used: int = 0
    steps: int = 0
    token_budget: int = field(default_factory=lambda: settings.run_token_budget)
    step_budget: int = field(default_factory=lambda: settings.run_step_budget)


current_run: contextvars.ContextVar[Optional[RunContext]] = contextvars.ContextVar("current_run", default=None)
_current_span: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("current_span", default=None)


@contextmanager
def run_context(ctx: RunContext) -> Iterator[RunContext]:
    tok = current_run.set(ctx)
    try:
        yield ctx
    finally:
        current_run.reset(tok)


def current_run_id() -> Optional[str]:
    c = current_run.get()
    return c.run_id if c else None


# ---------------------------------------------------------------------------- Azure Application Insights
_otel_tracer = None


def _os_trust_session():
    """A requests session that verifies HTTPS against the operating system's certificate store (Windows/macOS/Linux),
    which is where a company's inspection-proxy certificate is installed. Verification stays ON. Only the trace
    exporter uses this. Returns None (default certifi bundle) when 'truststore' is not installed."""
    try:
        import ssl

        import requests
        import truststore
        from requests.adapters import HTTPAdapter

        class _Adapter(HTTPAdapter):
            def init_poolmanager(self, *a, **k):
                k["ssl_context"] = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                super().init_poolmanager(*a, **k)

            def proxy_manager_for(self, proxy, **k):
                k["ssl_context"] = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                return super().proxy_manager_for(proxy, **k)

        sess = requests.Session()
        sess.mount("https://", _Adapter())
        return sess
    except Exception as e:  # noqa: BLE001
        log.warning("Trace export uses the default certificate bundle (pip install truststore to use the OS store): %s", e)
        return None


def appinsights_connection() -> str:
    return os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING", "").strip()


# the exporter otherwise reports its own usage to Microsoft; only QAForge's traces should leave this server
os.environ.setdefault("APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL", "true")


def _appinsights_exporter(**kw: Any):
    from azure.monitor.opentelemetry.exporter import AzureMonitorTraceExporter

    session = _os_trust_session()
    if session is not None:
        from azure.core.pipeline.transport import RequestsTransport
        kw["transport"] = RequestsTransport(session=session, session_owner=False)
    return AzureMonitorTraceExporter(connection_string=appinsights_connection(), **kw)


# whether export actually started, for Operations → Observability: "configured" and "exporting" are not the same thing
export_state: dict[str, str] = {}


def _get_otel():
    global _otel_tracer
    if _otel_tracer is not None or not appinsights_connection():
        return _otel_tracer
    try:  # optional dependency
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": "qaforge"}))
        provider.add_span_processor(BatchSpanProcessor(_appinsights_exporter()))
        trace.set_tracer_provider(provider)
        export_state["appinsights"] = "exporting"
        _otel_tracer = trace.get_tracer("qaforge")
    except Exception as e:  # noqa: BLE001
        # the type only: an exporter's message can repeat the connection string
        export_state["appinsights"] = f"failed to start ({type(e).__name__})"
        log.warning("Application Insights export disabled: %s", type(e).__name__)
        _otel_tracer = False
    return _otel_tracer


def test_appinsights() -> dict:
    """Send one trace now and report whether Azure accepted it. Nothing about the project is in it."""
    if not appinsights_connection():
        return {"ok": False, "detail": "APPLICATIONINSIGHTS_CONNECTION_STRING is not set. Add it to .env and restart."}
    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExportResult
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

        memory = InMemorySpanExporter()
        provider = TracerProvider(resource=Resource.create({"service.name": "qaforge"}))
        provider.add_span_processor(SimpleSpanProcessor(memory))
        with provider.get_tracer("qaforge").start_as_current_span("qaforge:connection-test"):
            pass
        result = _appinsights_exporter(disable_offline_storage=True).export(memory.get_finished_spans())
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"The trace could not be sent ({type(e).__name__}). Check the connection string and the server log."}
    if result == SpanExportResult.SUCCESS:
        return {"ok": True, "detail": "Azure accepted a test trace. It appears in Application Insights → Transaction search within a few minutes."}
    return {"ok": False, "detail": "Azure did not accept the trace. Check the connection string and that this server can reach Azure."}


# ------------------------------------------------------------------------------- spans
@contextmanager
def span(name: str, kind: str, **attributes: Any) -> Iterator[dict]:
    """Record a span. Yields a dict callers can add attributes to."""
    from app.db.models import Span
    from app.db.session import session_scope

    span_id = new_id("sp_")
    parent = _current_span.get()
    tok = _current_span.set(span_id)
    attrs: dict = dict(attributes)
    status = "ok"
    start_wall = utcnow()
    t0 = time.perf_counter()
    otel = _get_otel()
    otel_cm = otel.start_as_current_span(f"{kind}:{name}") if otel else None
    otel_span = otel_cm.__enter__() if otel_cm else None
    try:
        yield attrs
    except Exception as e:
        status = "error"
        attrs["error"] = f"{type(e).__name__}: {e}"[:500]
        raise
    finally:
        _current_span.reset(tok)
        if kind == "tool" and attrs.get("ok") is False:
            status = "error"                    # the tool answered, and its answer was an error
        for key in ("error", "attempts"):       # error texts can quote what was sent: redact before storing or exporting
            if attrs.get(key):
                attrs[key] = clean(attrs[key])
        dur = int((time.perf_counter() - t0) * 1000)
        if otel_span is not None:
            for k, v in attrs.items():
                try:
                    otel_span.set_attribute(f"qaforge.{k}", v if isinstance(v, (str, int, float, bool)) else json.dumps(v, default=str)[:1000])
                except Exception:
                    pass
            if status == "error":
                try:
                    from opentelemetry.trace import Status, StatusCode
                    otel_span.set_status(Status(StatusCode.ERROR))
                except Exception:
                    pass
            otel_cm.__exit__(None, None, None)
        try:
            with session_scope() as s:
                s.add(Span(id=span_id, run_id=current_run_id(), parent_id=parent, name=name, kind=kind,
                           status=status, attributes=_jsonable(attrs), start=start_wall, duration_ms=dur))
        except Exception as e:  # tracing must never break the product
            log.debug("span write failed: %s", e)


def _jsonable(d: dict) -> dict:
    return json.loads(json.dumps(d, default=str))


# ------------------------------------------------------------------------- audit / guardrails
def audit(actor: str, action: str, target: str = "", details: Optional[dict] = None, run_id: Optional[str] = None) -> None:
    from app.db.models import AuditEvent
    from app.db.session import session_scope

    try:
        with session_scope() as s:
            s.add(AuditEvent(run_id=run_id or current_run_id(), actor=actor, action=action, target=target,
                             details=_jsonable(details or {})))
    except Exception as e:  # pragma: no cover
        log.warning("audit write failed: %s", e)


def guardrail_event(layer: str, rule: str, outcome: str, details: Optional[dict] = None) -> None:
    from app.db.models import GuardrailEvent
    from app.db.session import session_scope

    try:
        with session_scope() as s:
            s.add(GuardrailEvent(run_id=current_run_id(), layer=layer, rule=rule, outcome=outcome,
                                 details=_jsonable(details or {})))
    except Exception as e:  # pragma: no cover
        log.debug("guardrail event write failed: %s", e)
