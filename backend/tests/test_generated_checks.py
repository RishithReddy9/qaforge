"""Checks on generated pytest files: they caught the broken API tests (no markers, unknown fixtures, browser code in
API tests, `from pytest import record_property`). Plus the redaction fixes that caused the missing markers."""
from app.testing.generated_checks import conftest_fixtures, marker_problems, python_problems

CONFTEST = '''
import pytest

@pytest.fixture(scope="session")
def api():
    return object()

@pytest.fixture
def reset_data(api):
    yield

@pytest.fixture(name="manager_headers")
def _mh():
    return {}
'''

GOOD = '''
import pytest
from tests.support import as_user

@pytest.mark.api
@pytest.mark.case("C9033")
def test_meals_over_limit(api, reset_data, record_property):
    record_property("qaforge_case", "C9033")
    assert api

@pytest.mark.case("C9034")
@pytest.mark.parametrize("amount, ok", [("2000", True), ("2000.01", False)])
def test_meals_boundary(api, amount, ok, manager_headers):
    assert api
'''

BROKEN = '''
import pytest
from pytest import record_property

def test_error_text(api, payload, expected_error):
    """C9031: error text"""
    assert api

def test_refresh_keeps_values(page, base_url):
    page.goto(base_url)
'''


def _fixtures():
    return conftest_fixtures(["tests/conftest.py", "app/main.py"], lambda p: CONFTEST if p.endswith("conftest.py") else "")


def test_fixtures_are_read_from_conftest_including_aliases():
    assert _fixtures() == {"api", "reset_data", "manager_headers"}


def test_a_correct_api_test_file_has_no_problems():
    assert python_problems(GOOD, "api", _fixtures()) == []
    assert marker_problems({"tests/generated/test_x.py": GOOD}, ["C9033", "C9034"]) == []


def test_the_broken_generated_api_test_is_caught():
    problems = " | ".join(python_problems(BROKEN, "api", _fixtures()))
    assert "from pytest import record_property" in problems and "take it as a test argument" in problems
    assert "payload, expected_error" in problems                     # not fixtures, not parametrized
    assert "test_refresh_keeps_values uses the browser (page)" in problems
    assert "drives a browser" in problems
    missing = marker_problems({"tests/generated/test_x.py": BROKEN}, ["C9031", "C9032"])
    assert missing and "C9031, C9032" in missing[0]                  # a docstring id is not a marker


def test_browser_tests_may_use_playwright_fixtures():
    code = 'import pytest\nfrom playwright.sync_api import expect\n\n@pytest.mark.case("C1")\ndef test_ui(page, base_url):\n    page.goto(base_url)\n    expect(page).to_have_title("Claims")\n'
    assert python_problems(code, "browser", set()) == []


def test_decorators_are_not_redacted_as_email_addresses():
    from app.safety.azure_guardrails import _plausible
    assert not _plausible("Email", "with @pytest.mark.case")
    assert not _plausible("Email", "@app.get")
    assert _plausible("Email", "priya.po@example.com")


def test_only_listed_synthetic_users_escape_person_redaction(monkeypatch):
    from app.governance import policy
    from app.safety.azure_guardrails import _plausible
    monkeypatch.setattr(policy, "pii_allow_names", lambda: frozenset({"alex"}))
    assert not _plausible("Person", "Alex")            # a listed demo handle is kept
    assert _plausible("Person", "Priya Sharma")        # a real-looking name is still redacted
