"""Static policy for generated test files. The target repository is never used to load a parser."""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path, PurePosixPath

from app.core.config import ROOT_DIR
from app.guardrails.output_guards import _SECRET_RE, check_generated_python
from app.safety import azure_guardrails

_PARSER = Path(__file__).resolve().parents[1] / "guardrails" / "check-test-script.cjs"
_IMPORTS = {"jest": ["@jest/globals"], "vitest": ["vitest"], "playwright": ["@playwright/test"]}


def _javascript(path: str, content: str, framework: str, files: list[str]) -> dict:
    compiler = Path(os.getenv("QAFORGE_TYPESCRIPT_COMPILER") or ROOT_DIR / "frontend/node_modules/typescript").resolve()
    if not compiler.is_dir():
        return {"compiled": False, "issues": ["The QAForge TypeScript parser is unavailable."]}
    payload = {"filename": path, "code": content, "compiler": str(compiler), "imports": _IMPORTS[framework], "existing": files}
    try:
        result = subprocess.run(["node", str(_PARSER)], input=json.dumps(payload), capture_output=True, text=True,
                                encoding="utf-8", check=True, timeout=10)
        verdict = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"compiled": False, "issues": ["The QAForge TypeScript parser could not validate this script."]}
    if _SECRET_RE.search(content):
        verdict["issues"].append("Possible hard-coded secret")
    if not re.search(r"\b(?:expect|assert)\s*\(", content):
        verdict["issues"].append("No assertions found")
    match = azure_guardrails.protected_material(content, path)
    if match and match.detected:
        verdict["issues"].append("Protected material matches public code")
    return verdict


def validate(path: str, content: str, target: dict, files: list[str]) -> dict:
    name = PurePosixPath(path)
    directory = PurePosixPath(target["directory"])
    issues = []
    if (not path or name.is_absolute() or str(name) != path or ".." in name.parts or "\\" in path or ":" in path
            or directory not in name.parents or path in files):
        issues.append("Use a new file inside the selected generated tests directory.")
    language = target["language"]
    expected = r"test_\w+\.py" if language == "python" else r"[\w.-]+\.(?:spec|test)\." + ("ts" if language == "typescript" else "js")
    if not re.fullmatch(expected, name.name):
        issues.append("Use a test filename for the selected framework and language.")
    if issues:
        return {"compiled": False, "ok": False, "issues": issues}
    if language == "python":
        modules = {path.removesuffix(".py").replace("/", ".").removesuffix(".__init__") for path in files if path.endswith(".py")}
        verdict = check_generated_python(content, path, modules | {module.split(".")[0] for module in modules})
    else:
        verdict = _javascript(path, content, target["framework"], files)
    verdict["ok"] = verdict["compiled"] and not verdict["issues"]
    return verdict
