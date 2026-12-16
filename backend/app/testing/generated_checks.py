"""Checks on generated pytest files that static validation cannot see without the repository's fixtures.

They catch the mistakes that made generated API tests unusable: a missing case marker, a test argument that is
neither a fixture nor parametrized, `from pytest import record_property` (a fixture, not an importable name), and
browser code in an API test. The Automation Engineer sends what they find back to the model for one repair round."""
from __future__ import annotations

import ast
import re
from typing import Callable

# fixtures pytest itself provides
PYTEST_FIXTURES = {
    "request", "tmp_path", "tmp_path_factory", "tmpdir", "tmpdir_factory", "monkeypatch", "capsys", "capsysbinary",
    "capfd", "capfdbinary", "caplog", "record_property", "record_testsuite_property", "record_xml_attribute",
    "pytestconfig", "cache", "recwarn", "doctest_namespace", "testdir", "pytester",
    "base_url",                      # pytest-base-url (installed with pytest-playwright); API tests use it too
}
# fixtures pytest-playwright adds; only browser tests may use them
BROWSER_FIXTURES = {"page", "context", "browser", "browser_context_args", "browser_name", "browser_type", "playwright",
                    "launch_browser", "new_context", "is_chromium", "is_firefox", "is_webkit", "device", "assert_snapshot"}


def _fixture_decorated(fn: ast.AST) -> list[str]:
    names = []
    for dec in getattr(fn, "decorator_list", []):
        target = dec.func if isinstance(dec, ast.Call) else dec
        text = ast.unparse(target)
        if text.endswith("fixture"):
            alias = next((k.value.value for k in getattr(dec, "keywords", []) if k.arg == "name" and isinstance(k.value, ast.Constant)), None)
            names.append(alias or fn.name)
    return names


def conftest_fixtures(files: list[str], read: Callable[[str], str]) -> set[str]:
    """Fixture names defined in the repository's conftest.py files."""
    found: set[str] = set()
    for path in files:
        if not path.endswith("conftest.py"):
            continue
        try:
            tree = ast.parse(read(path) or "")
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                found.update(_fixture_decorated(node))
    return found


def _parametrized(fn: ast.AST) -> set[str]:
    names: set[str] = set()
    for dec in getattr(fn, "decorator_list", []):
        if isinstance(dec, ast.Call) and ast.unparse(dec.func).endswith("parametrize") and dec.args:
            first = dec.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                names.update(n.strip() for n in first.value.split(",") if n.strip())
            elif isinstance(first, (ast.List, ast.Tuple)):
                names.update(e.value for e in first.elts if isinstance(e, ast.Constant) and isinstance(e.value, str))
    return names


def python_problems(content: str, kind: str, fixtures: set[str]) -> list[str]:
    """Problems in one generated pytest file. `kind` is the test type (api, browser, unit…)."""
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []                                  # static validation already reports syntax errors
    problems: list[str] = []
    try:
        import pytest
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "pytest":
                bad = [a.name for a in node.names if not hasattr(pytest, a.name)]
                if bad:
                    problems.append(f"`from pytest import {', '.join(bad)}` does not exist: "
                                    + ("record_property is a fixture; take it as a test argument." if "record_property" in bad else "remove it."))
    except ImportError:  # pragma: no cover - pytest is always installed where QAForge runs
        pass
    local = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and _fixture_decorated(n)}
    allowed = fixtures | PYTEST_FIXTURES | local | (BROWSER_FIXTURES if kind == "browser" else set())
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or not fn.name.startswith("test_"):
            continue
        args = [a.arg for a in fn.args.args + fn.args.kwonlyargs if a.arg not in ("self", "cls")]
        if kind != "browser" and any(a in BROWSER_FIXTURES for a in args):
            problems.append(f"{fn.name} uses the browser ({', '.join(a for a in args if a in BROWSER_FIXTURES)}); "
                            f"a {kind} test must not. Leave browser cases out or call the API instead.")
            continue
        unknown = [a for a in args if a not in allowed and a not in _parametrized(fn)]
        if unknown:
            problems.append(f"{fn.name} takes {', '.join(unknown)}, which is neither a fixture of this repository nor "
                            "parametrized. Use only the listed fixtures or add @pytest.mark.parametrize.")
    if kind != "browser" and re.search(r"\bpage\.(?:goto|get_by_|locator|click|fill|reload)\b", content):
        problems.append(f"The file drives a browser (page.…); a {kind} test must not.")
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or not fn.name.startswith("test_"):
            continue
        calls = {ast.unparse(n.func) for n in ast.walk(fn) if isinstance(n, ast.Call)}
        if any(c.endswith(("pytest.skip", "pytest.xfail")) for c in calls) and not any(isinstance(n, ast.Assert) for n in ast.walk(fn)):
            problems.append(f"{fn.name} only skips. Leave a case out when this test type cannot check it; a skipped test proves nothing.")
        elif not _asserts(fn, calls):
            problems.append(f"{fn.name} has no assertion, so it can never fail.")
    if any(c in content for c in ("time.sleep(", "asyncio.sleep(", "wait_for_timeout(")):
        problems.append("Fixed waits (sleep / wait_for_timeout) make tests slow and flaky: wait for a condition instead.")
    urls = sorted({n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                   and re.match(r"https?://", n.value) and not re.match(r"https?://(?:example\.(?:com|org)|localhost)", n.value)})
    if urls:
        problems.append(f"Hard-coded address {urls[0]}: use the base URL / API fixture so the tests run in every environment.")
    return list(dict.fromkeys(problems))


def _asserts(fn: ast.AST, calls: set[str]) -> bool:
    if any(isinstance(n, ast.Assert) for n in ast.walk(fn)):
        return True
    return any(c.endswith(("pytest.raises", "pytest.warns")) or c == "expect" or c.split(".")[-1].startswith(("assert", "expect", "to_"))
               for c in calls)


_JS_TEST = re.compile(r"\b(?:test|it)(?:\.only)?\(\s*(['\"`])(.+?)\1\s*,\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>\s*\{", re.S)


def js_problems(content: str, kind: str) -> list[str]:
    """The same rules for Jest / Vitest / Playwright tests (no parser: regular expressions on the source)."""
    problems: list[str] = []
    if re.search(r"\b(?:test|it|describe)\.skip\(", content):
        problems.append("A skipped test proves nothing: leave the case out instead.")
    starts = [m for m in _JS_TEST.finditer(content)]
    for i, m in enumerate(starts):
        body = content[m.end(): starts[i + 1].start() if i + 1 < len(starts) else len(content)]
        if "expect(" not in body and "assert" not in body:
            problems.append(f"'{m.group(2)[:60]}' has no expect(...), so it can never fail.")
    if re.search(r"\bwaitForTimeout\(|setTimeout\(", content):
        problems.append("Fixed waits (waitForTimeout / setTimeout) make tests flaky: wait for a condition instead.")
    if m := re.search(r"['\"`](https?://(?!localhost|example\.)[^'\"`]+)", content):
        problems.append(f"Hard-coded address {m.group(1)}: use baseURL / the configured client.")
    if kind != "browser" and re.search(r"\bpage\.(?:goto|click|fill|locator|getBy)", content):
        problems.append(f"The file drives a browser (page.…); a {kind} test must not.")
    return list(dict.fromkeys(problems))


def marker_problems(files: dict[str, str], case_ids: list[str]) -> list[str]:
    from app.testing.library import case_markers
    found = case_markers(files)
    wanted = set(case_ids)
    problems = []
    if missing := sorted(wanted - found):
        problems.append("No test carries @pytest.mark.case(...) for: " + ", ".join(missing) + ". Put the decorator "
                        "directly above each test function, one per approved case.")
    if extra := sorted(found - wanted):
        problems.append("Case markers for cases that were not selected: " + ", ".join(extra) + ".")
    return problems
