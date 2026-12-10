"""Shared fixtures for the ShopPay UI tests.

* base_url        — the app under test (SAMPLE_APP_URL, default http://localhost:8100)
* DOM snapshots   — after every test the page HTML is saved to $QAFORGE_DOM_DIR/<test>.html. Jenkins archives
                    them, and QAForge's triage / self-healing agents compare the last passing and current DOM.
* quarantine      — tests listed in $QAFORGE_QUARANTINE_FILE (Jenkins) or in quarantine.json at the repo root
                    (committed by QAForge when it runs on GitHub Actions) are skipped as flaky.
* fast failures   — default Playwright timeout 5s so broken locators fail quickly.
"""
import json
import os
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def base_url() -> str:  # session scope: pytest-playwright's browser_context_args depends on it
    return os.getenv("SAMPLE_APP_URL", "http://localhost:8100")


def pytest_configure(config):
    config.addinivalue_line("markers", "case(id): link a test to a test management case id")


def pytest_collection_modifyitems(config, items):
    qfile = os.getenv("QAFORGE_QUARANTINE_FILE") or str(Path(__file__).resolve().parent.parent / "quarantine.json")
    if not Path(qfile).exists():
        return
    quarantined = json.loads(Path(qfile).read_text(encoding="utf-8"))
    for item in items:
        if item.originalname in quarantined:
            item.add_marker(pytest.mark.skip(reason=f"quarantined by QAForge: {quarantined[item.originalname].get('reason', '')[:80]}"))


@pytest.fixture(autouse=True)
def _fast_timeouts(request):
    if "page" in request.fixturenames:
        request.getfixturevalue("page").set_default_timeout(5000)
    yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    dom_dir = os.getenv("QAFORGE_DOM_DIR")
    if rep.when != "call" or not dom_dir:
        return
    page = item.funcargs.get("page")
    if page is None:
        return
    try:
        Path(dom_dir).mkdir(parents=True, exist_ok=True)
        (Path(dom_dir) / f"{item.originalname}.html").write_text(page.content(), encoding="utf-8")
    except Exception:
        pass
