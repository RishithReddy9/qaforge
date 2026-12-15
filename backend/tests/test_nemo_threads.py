"""NeMo checks from several worker threads must neither hang nor wait forever (story runs got stuck on a step)."""
import asyncio
import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("nemoguardrails")
from nemoguardrails.rails.llm.options import RailStatus  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.safety import nemo  # noqa: E402


class LoopBoundRails:
    """Like NeMo with an async HTTP client: the first event loop it runs on is the only one it works on."""

    def __init__(self):
        self.loop = None

    async def check_async(self, messages, rail_types=None):
        loop = asyncio.get_running_loop()
        self.loop = self.loop or loop
        if loop is not self.loop:
            await asyncio.Future()            # a client bound to another loop never answers
        await asyncio.sleep(0.01)
        return SimpleNamespace(status=RailStatus.PASSED, content="")


class NeverAnswers:
    async def check_async(self, messages, rail_types=None):
        await asyncio.Future()


@pytest.fixture
def managed_safety(monkeypatch):
    monkeypatch.setenv("QAFORGE_REQUIRE_MANAGED_SAFETY", "true")


def test_checks_from_many_threads_all_finish(managed_safety, monkeypatch):
    monkeypatch.setattr(nemo, "_rails", lambda: rails)
    rails = LoopBoundRails()
    results: dict[int, bool] = {}

    def worker(i):
        results[i] = nemo.allows(f"test case text {i}", "input", "test")

    threads = [threading.Thread(target=worker, args=(i,), daemon=True) for i in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert not any(t.is_alive() for t in threads), "a guardrail check hung"
    assert results == {i: True for i in range(6)}


def test_a_check_that_never_answers_fails_instead_of_hanging(managed_safety, monkeypatch):
    monkeypatch.setattr(nemo, "_rails", lambda: NeverAnswers())
    monkeypatch.setattr(settings, "llm_timeout_s", 1)
    started = time.perf_counter()
    with pytest.raises(nemo.SafetyUnavailable):
        nemo.allows("some text", "output", "test")
    assert time.perf_counter() - started < 5
