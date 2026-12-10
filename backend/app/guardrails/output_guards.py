"""Output guardrails: JSON extraction + schema validation, grounding checks, generated-code checks
(syntax, secrets scan, forbidden calls)."""
from __future__ import annotations

import ast
import json
import re
from typing import Iterable, Optional, Type, TypeVar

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
_FORBIDDEN_CALLS = ("os.system", "subprocess", "shutil.rmtree", "eval(", "exec(", "__import__", "requests.post(\"http")


def check_generated_python(code: str, filename: str = "<generated>") -> dict:
    issues: list[str] = []
    try:
        ast.parse(code, filename=filename)
        compiled = True
    except SyntaxError as e:
        compiled = False
        issues.append(f"SyntaxError line {e.lineno}: {e.msg}")
    if _SECRET_RE.search(code):
        issues.append("Possible hard-coded secret")
    for f in _FORBIDDEN_CALLS:
        if f in code:
            issues.append(f"Forbidden call: {f}")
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
