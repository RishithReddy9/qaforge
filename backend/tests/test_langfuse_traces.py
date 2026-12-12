"""Check workspace isolation and safe correlation with locally recorded activity."""

import json

import httpx
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import select

from app.core import observability
from app.db.base import new_id
from app.db.models import Span, WorkflowRun
from app.db.session import session_scope
from app.reporting import langfuse


def test_otel_tags_and_trace_ids_are_shared_across_workspace_spans(monkeypatch):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(observability, "_otel_tracer", provider.get_tracer("qaforge-test"))
    monkeypatch.setattr(observability, "export_state", {"langfuse": "exporting"})
    run_id = new_id("trace_test_")

    with observability.run_context(observability.RunContext(run_id, "LFQA")):
        with observability.span("workflow:story_to_tests", "workflow"):
            with pytest.raises(ValueError):
                with observability.span("ci.get_run", "tool"):
                    raise ValueError("example provider message")

    child, root = exporter.get_finished_spans()
    assert child.context.trace_id == root.context.trace_id
    assert child.attributes["langfuse.observation.level"] == "ERROR"
    assert all(item.attributes["langfuse.trace.tags"] == ("qaforge-workspace:LFQA",) for item in (child, root))
    with session_scope() as s:
        spans = list(s.scalars(select(Span).where(Span.run_id == run_id)))
    assert {item.attributes["langfuse_trace_id"] for item in spans} == {f"{root.context.trace_id:032x}"}


def test_trace_page_rechecks_workspace_tags_and_links_only_scoped_activity(monkeypatch):
    monkeypatch.setenv("LANGFUSE_BASE_URL", "https://langfuse.example")
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "test-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "test-secret")
    wanted, other = "LFQA", "LFOTHER"
    tag = observability.langfuse_workspace_tag(wanted)
    other_tag = observability.langfuse_workspace_tag(other)
    run, trace_id = new_id("run_"), "1" * 32
    with session_scope() as s:
        s.add(WorkflowRun(id=run, project=wanted, workflow="story_to_tests", status="completed", subject="LFQA-1"))
        for workspace, kind, status in [(wanted, "workflow", "ok"), (wanted, "tool", "error"), (other, "llm", "ok")]:
            s.add(Span(run_id=run, name=kind, kind=kind, status=status,
                       attributes={"workspace": workspace, "langfuse_trace_id": trace_id}))

    root = {"traceId": trace_id, "projectId": "sample-project", "tags": [tag], "isRootObservation": True,
            "traceName": "workflow:story_to_tests", "level": "DEFAULT",
            "startTime": "2026-12-12T12:00:00Z", "endTime": "2026-12-12T12:00:01.500Z",
            "input": "should never reach the browser", "output": "should never reach the browser"}

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/public/v2/observations"
        assert request.url.params["cursor"] == "current-page"
        assert "io" not in request.url.params["fields"].split(",")
        assert json.loads(request.url.params["filter"])[0]["value"] == [tag]
        return httpx.Response(200, json={"data": [
            {**root, "traceId": "other-trace", "tags": [other_tag]},
            {**root, "traceId": "mixed-trace", "tags": [tag, other_tag]},
            {**root, "traceId": "untagged", "tags": []},
            root,
        ], "meta": {"cursor": "next-page"}})

    client = httpx.Client(transport=httpx.MockTransport(respond))
    monkeypatch.setattr(langfuse.httpx, "Client", lambda **_: client)
    result = langfuse.traces(wanted, 7, "current-page")
    assert result["status"] == "ready"
    assert result["next_cursor"] == "next-page"
    assert [item["id"] for item in result["traces"]] == [trace_id]
    item = result["traces"][0]
    assert item["duration_ms"] == 1500
    assert item["url"] == f"https://langfuse.example/project/sample-project/traces/{trace_id}"
    assert item["activity"] == {"run_id": run, "steps": 2, "tool_calls": 1, "model_calls": 0, "failed_steps": 1}
    assert "input" not in item and "output" not in item


def test_missing_keys_does_not_contact_langfuse(monkeypatch):
    monkeypatch.setattr(observability, "export_state", {})
    for key in ("LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        monkeypatch.delenv(key, raising=False)

    def unexpected_client(**_):
        raise AssertionError("Missing credentials must not trigger a request")

    monkeypatch.setattr(langfuse.httpx, "Client", unexpected_client)
    result = langfuse.traces("LFQA", 7)
    assert result["status"] == "setup"
    assert result["traces"] == []
