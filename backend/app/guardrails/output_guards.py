"""Output guardrails: JSON extraction + schema validation, grounding checks, generated-code checks
(syntax, secrets scan, forbidden calls)."""
from __future__ import annotations

import ast
import json
import re
from typing import Iterable, Optional, Type, TypeVar
from urllib.parse import urlsplit

from pydantic import BaseModel, ValidationError

from app.core.observability import guardrail_event
from app.safety import azure_guardrails

T = TypeVar("T", bound=BaseModel)


class SchemaError(Exception):
    pass


def extract_json(text: str) -> dict:
    t = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", t)
    if fence:
        t = fence.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    start, end = t.find("{"), t.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(t[start:end + 1])
        except json.JSONDecodeError as e:
            raise SchemaError(f"Invalid JSON: {e}") from e
    raise SchemaError("No JSON object found in model output")


def validate_schema(text: str, schema: Type[T]) -> T:
    try:
        data = extract_json(text)
        return schema.model_validate(data)
    except (SchemaError, ValidationError) as e:
        guardrail_event("output", "schema_validation", "flagged", {"schema": schema.__name__, "error": str(e)[:400]})
        raise SchemaError(str(e)) from e


# ----------------------------------------------------------------------------- grounding
def check_grounding(items: Iterable[dict], known_sources: set[str], field: str = "sources") -> list[str]:
    """Return ids of items whose sources are empty or all unknown."""
    bad = []
    known_l = {k.lower() for k in known_sources}
    for it in items:
        srcs = it.get(field) or []
        ok = False
        for s in srcs:
            s_l = str(s).lower()
            if any(k in s_l or s_l in k for k in known_l if k):
                ok = True
                break
        if not ok:
            bad.append(it.get("id") or it.get("case_key") or it.get("title", "?"))
    outcome = "flagged" if bad else "passed"
    guardrail_event("output", "grounding_check", outcome, {"ungrounded": bad[:20]})
    return bad


# ------------------------------------------------------------------------ generated code
_SECRET_RE = re.compile(
    r"(?i)(?:api[_-]?key|secret|password|token)\s*=\s*['\"][^'\"]{6,}['\"]|\b(?:sk|gsk|AIza)[-_A-Za-z0-9]{16,}\b")
# What a browser test needs, and nothing else: no operating system, files, processes or network libraries.
ALLOWED_IMPORTS = {"__future__", "collections", "dataclasses", "datetime", "decimal", "enum", "functools", "itertools",
                   "json", "math", "playwright", "pytest", "random", "re", "string", "time", "typing", "uuid",
                   "tests", "pages", "conftest"}                       # the last three: the repository's own test code
FORBIDDEN_NAMES = {"__builtins__", "__import__", "breakpoint", "compile", "eval", "exec", "getattr", "globals",
                   "input", "locals", "open", "setattr", "vars"}
_URL_RE = re.compile(r"\b(?:https?|wss?|ftp)://(?:[^/\s'\"@]*@)?([^/\s'\":?#]+)", re.IGNORECASE)
_PAGE_NETWORK = ("fetch(", "xmlhttprequest", "sendbeacon", "websocket(", "importscripts(")
_FILE_METHODS = {"add_init_script", "add_script_tag", "add_style_tag"}          # with path=..., they read a file


def _unsafe(tree: ast.AST, allowed_hosts: set[str]) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [f"Import not allowed: {a.name}" for a in node.names if a.name.split(".")[0] not in ALLOWED_IMPORTS]
        elif isinstance(node, ast.ImportFrom) and not node.level:               # relative imports stay in the repository
            if (node.module or "").split(".")[0] not in ALLOWED_IMPORTS:
                found.append(f"Import not allowed: {node.module}")
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
            found.append(f"Not allowed: {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr == "request":                                          # page.request: HTTP to any address
                found.append("Not allowed: direct HTTP requests (.request)")
            elif node.attr.startswith("__") and node.attr.endswith("__") and node.attr not in ("__init__", "__name__"):
                found.append(f"Not allowed: {node.attr}")
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in _FILE_METHODS and any(k.arg == "path" for k in node.keywords):
                found.append(f"Reads a file: {node.func.attr}(path=...)")
            if node.func.attr == "set_input_files":
                for arg in ast.walk(node):
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and (
                            arg.value.startswith(("/", "~", "\\")) or ".." in arg.value or ":" in arg.value[:3]):
                        found.append("Reads a file outside the repository: set_input_files")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            for host in _URL_RE.findall(node.value):
                if host.lower() not in allowed_hosts:
                    found.append(f"Contacts another site: {host}")
            if any(marker in node.value.lower().replace(" ", "") for marker in _PAGE_NETWORK):
                found.append("Makes a network call from inside the page")
    return list(dict.fromkeys(found))


def check_generated_python(code: str, filename: str = "<generated>", app_url: str = "", original: Optional[str] = None) -> dict:
    """Static checks on code a model wrote. `app_url` is the one site it may name. `original` is the file being changed:
    only what the change ADDS is reported."""
    issues: list[str] = []
    allowed = {"localhost", "127.0.0.1", (urlsplit(app_url).hostname or "").lower()} - {""}
    try:
        tree = ast.parse(code, filename=filename)
        compiled = True
        unsafe = _unsafe(tree, allowed)
        if original is not None:
            try:
                unsafe = [i for i in unsafe if i not in set(_unsafe(ast.parse(original), allowed))]
            except SyntaxError:
                pass
        issues += unsafe
    except SyntaxError as e:
        compiled = False
        issues.append(f"SyntaxError line {e.lineno}: {e.msg}")
    if _SECRET_RE.search(code) and not (original and _SECRET_RE.search(original)):
        issues.append("Possible hard-coded secret")
    pm = azure_guardrails.protected_material(code, filename)         # GUARDRAIL_PROVIDER=azure|both
    if pm and pm.detected:
        issues.append("Protected material: matches public code" + (f" ({', '.join(pm.citations[:2])})" if pm.citations else ""))
    is_test_file = filename.rsplit("/", 1)[-1].startswith("test_")
    if is_test_file and "page." in code and "expect(" not in code and "assert" not in code:
        issues.append("No assertions found")
    result = {"compiled": compiled, "issues": issues, "ok": compiled and not issues}
    guardrail_event("output", "code_checks", "passed" if result["ok"] else "flagged",
                    {"file": filename, "issues": issues})
    return result


def first_error(e: Optional[Exception]) -> str:
    return f"{type(e).__name__}: {e}"[:300] if e else ""
