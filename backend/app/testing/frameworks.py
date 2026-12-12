"""Detect supported test frameworks from repository manifests and existing tests."""
from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Callable

MODES = {
    "pytest": ("unit", "api", "integration"),
    "pytest-playwright": ("browser", "api"),
    "jest": ("unit", "integration"),
    "vitest": ("unit", "integration"),
    "playwright": ("browser", "api"),
}
LABELS = {"pytest": "pytest", "pytest-playwright": "pytest + Playwright", "jest": "Jest", "vitest": "Vitest", "playwright": "Playwright"}
PYTHON = {"pytest", "pytest-playwright"}
NODE_PACKAGE = {"jest": "jest", "vitest": "vitest", "playwright": "@playwright/test"}
TEST_FILE = re.compile(r"(?:^|/)(?:test_[^/]+\.py|[^/]+_(?:test)\.py|[^/]+\.(?:test|spec)\.[cm]?[jt]sx?)$")


def detect(files: list[str], read: Callable[[str], str]) -> list[dict]:
    tests = [path for path in files if TEST_FILE.search(path) and "/generated/" not in f"/{path}"]
    entries = set(files)
    options: dict[str, dict] = {}

    def add(framework: str, root: str, candidates: list[str]) -> None:
        language = "python" if framework in PYTHON else "typescript"
        if language == "typescript" and not any(path.endswith((".ts", ".tsx")) for path in candidates):
            if not any(posixpath.join(root, config) in entries for config in ("tsconfig.json", "playwright.config.ts", "vitest.config.ts", "jest.config.ts")):
                language = "javascript"
        selected = min(candidates, key=lambda path: (path.count("/"), path), default="")
        directory = posixpath.dirname(selected) if selected else posixpath.join(root, "tests")
        directory = posixpath.join(directory, "generated")
        for kind in MODES[framework]:
            identifier = f"{framework}:{kind}:{root}"
            options[identifier] = {"id": identifier, "framework": framework, "label": LABELS[framework], "kind": kind,
                                   "root": root, "directory": directory, "language": language}

    python_tests = [path for path in tests if path.endswith(".py")]
    manifest = "\n".join(read(path)[:24000] for path in sorted(entries & {"pyproject.toml", "pytest.ini", "requirements.txt", "requirements-test.txt", "requirements-dev.txt"}))
    if python_tests or "pytest" in manifest:
        add("pytest", "", python_tests)
        if "pytest-playwright" in manifest or any("playwright" in read(path)[:5000] for path in python_tests[:8]):
            add("pytest-playwright", "", python_tests)

    for path in sorted(path for path in entries if posixpath.basename(path) == "package.json")[:30]:
        try:
            package = json.loads(read(path))
        except (ValueError, TypeError):
            continue
        if not isinstance(package, dict):
            continue
        root = posixpath.dirname(path)
        dependencies = set(package.get("dependencies") or {}) | set(package.get("devDependencies") or {})
        candidates = [test for test in tests if (not root or test.startswith(f"{root}/")) and not test.endswith(".py")]
        for framework, dependency in NODE_PACKAGE.items():
            config = any(posixpath.join(root, f"{framework}.config.{ext}") in entries for ext in ("ts", "js", "mjs", "cjs"))
            if dependency in dependencies or config:
                add(framework, root, candidates)
    return list(options.values())
