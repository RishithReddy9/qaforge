"""The test contract of a project: what generated tests may use and must respect, so the model does not guess.

Built from the repository (deterministic) and from the application profile a lead confirmed in Setup:
  fixtures      conftest.py fixtures, with their first docstring line
  helpers       functions in test support modules (support.py, helpers.py, factories.py, utils.py), importable
  api           routes and request models parsed from the source (FastAPI / Flask / Express), with field defaults
  auth, users   how tests sign in and which synthetic test users exist (confirmed profile: auth, test_users)
  rules         conventions from the confirmed profile
  example       one existing test of the chosen kind, to copy the style from
Nothing here runs project code: Python is parsed with `ast`, JavaScript with regular expressions."""
from __future__ import annotations

import ast
import re
from pathlib import PurePosixPath
from typing import Callable

from app.testing.generated_checks import conftest_fixtures

HELPER_NAMES = ("support.py", "helpers.py", "factories.py", "utils.py", "builders.py")
_ROUTE_DECORATOR = re.compile(r"^(?:app|router|api|bp|blueprint)\.(get|post|put|patch|delete|route)$")
_JS_ROUTE = re.compile(r"\b(?:app|router)\.(get|post|put|patch|delete)\(\s*['\"`]([^'\"`]+)['\"`]")


def _doc(node: ast.AST) -> str:
    text = ast.get_docstring(node) or ""
    return text.strip().splitlines()[0][:160] if text.strip() else ""


def _signature(fn: ast.FunctionDef) -> str:
    args = [a.arg for a in fn.args.args]
    if fn.args.vararg:
        args.append("*" + fn.args.vararg.arg)
    args += [a.arg for a in fn.args.kwonlyargs]
    if fn.args.kwarg:
        args.append("**" + fn.args.kwarg.arg)
    return f"{fn.name}({', '.join(args)})"


def _module(path: str) -> str:
    return str(PurePosixPath(path).with_suffix("")).replace("/", ".")


def _parse(read: Callable[[str], str], path: str):
    try:
        return ast.parse(read(path) or "")
    except (SyntaxError, ValueError):
        return None


def fixtures_with_docs(files: list[str], read: Callable[[str], str]) -> dict[str, str]:
    names = {n for n in conftest_fixtures(files, read) if not n.startswith("_")}     # _private ones are autouse plumbing
    docs: dict[str, str] = {n: "" for n in names}
    for path in files:
        if path.endswith("conftest.py") and (tree := _parse(read, path)):
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in docs:
                    docs[node.name] = _doc(node)
    return docs


def helpers(files: list[str], read: Callable[[str], str]) -> list[dict]:
    out = []
    for path in files:
        if not (path.endswith(HELPER_NAMES) and "/generated/" not in f"/{path}") or not (tree := _parse(read, path)):
            continue
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                out.append({"import": f"from {_module(path)} import {node.name}", "signature": _signature(node), "doc": _doc(node)})
    return out[:30]


def _models(tree: ast.Module) -> dict[str, list[str]]:
    """Pydantic / dataclass-style request models: field, type and default."""
    out: dict[str, list[str]] = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and any(ast.unparse(b).endswith(("BaseModel", "Schema")) for b in node.bases):
            fields = []
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    default = "" if item.value is None else f" = {ast.unparse(item.value)[:40]}"
                    fields.append(f"{item.target.id}: {ast.unparse(item.annotation)[:40]}{default}")
            out[node.name] = fields
    return out


def api(files: list[str], read: Callable[[str], str]) -> dict:
    routes, models = [], {}
    for path in files:
        low = path.lower()
        if "/test" in f"/{low}" or low.startswith("tests/"):
            continue
        if path.endswith(".py") and (tree := _parse(read, path)):
            file_models = _models(tree)
            models.update(file_models)
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for dec in node.decorator_list:
                    if not (isinstance(dec, ast.Call) and _ROUTE_DECORATOR.match(ast.unparse(dec.func))):
                        continue
                    if not dec.args or not isinstance(dec.args[0], ast.Constant):
                        continue
                    method = ast.unparse(dec.func).rsplit(".", 1)[1].upper()
                    status = next((ast.unparse(k.value) for k in dec.keywords if k.arg == "status_code"), "")
                    body = next((ast.unparse(a.annotation) for a in node.args.args
                                 if a.annotation is not None and ast.unparse(a.annotation) in file_models), "")
                    if method == "ROUTE" or "HTMLResponse" in ast.unparse(dec):
                        continue                               # page routes: browser tests use the pages, not these
                    routes.append(f"{method} {dec.args[0].value}" + (f" body={body}" if body else "")
                                  + (f" -> {status}" if status else "") + (f"  # {_doc(node)}" if _doc(node) else ""))
        elif path.endswith((".js", ".ts", ".mjs", ".cjs")):
            routes += [f"{m.upper()} {p}" for m, p in _JS_ROUTE.findall(read(path) or "")]
    used = {r.split("body=")[1].split()[0] for r in routes if "body=" in r}
    return {"routes": routes[:60], "models": {k: v for k, v in models.items() if k in used or not used}}


def build(target: dict, files: list[str], read: Callable[[str], str], profile: dict | None = None,
          example_files: list[str] | None = None) -> dict:
    p = profile or {}
    example = ""
    for f in example_files or []:
        if (text := read(f) or "").strip():
            example = f"# {f}\n{text[:3000]}"
            break
    return {
        "kind": target.get("kind", ""), "framework": target.get("label", ""),
        "fixtures": fixtures_with_docs(files, read) if target.get("language") == "python" else {},
        "helpers": helpers(files, read) if target.get("language") == "python" else [],
        "api": api(files, read) if target.get("kind") in ("api", "integration") else {"routes": [], "models": {}},
        "auth": p.get("auth") or {}, "test_users": [u for u in p.get("test_users") or [] if isinstance(u, dict) and u.get("name")],
        "rules": [str(c) for c in p.get("conventions") or []][:10], "base_url": (p.get("run") or {}).get("base_url", ""),
        "confirmed": bool(p), "example": example,
    }


def render(c: dict) -> str:
    """The contract as the prompt block the Automation Engineer reads first."""
    lines = ["PROJECT TEST CONTRACT (from the repository and the confirmed application profile; follow it exactly):"]
    if c["fixtures"]:
        lines.append("Fixtures: " + "; ".join(f"{n}" + (f" ({d})" if d else "") for n, d in sorted(c["fixtures"].items())))
    if c["helpers"]:
        lines.append("Helpers (import them, never redefine):")
        lines += [f"  {h['import']}  # {h['signature']}" + (f": {h['doc']}" if h["doc"] else "") for h in c["helpers"]]
    if c["api"]["routes"]:
        lines.append("API routes (method path, request body model, success status):")
        lines += [f"  {r}" for r in c["api"]["routes"]]
    if c["api"]["models"]:
        lines.append("Request models (field: type = default; a field with a default may be left out and takes that value):")
        lines += [f"  {name}: {', '.join(fields)}" for name, fields in c["api"]["models"].items()]
    auth = c["auth"]
    if auth.get("type") not in (None, "", "unknown") or auth.get("notes"):
        lines.append(f"Sign-in: {auth.get('type', '')}. {auth.get('notes', '')}".strip())
    if c["test_users"]:
        lines.append("Test users (synthetic; use only these): " + "; ".join(
            f"{u['name']}" + (f" ({u.get('role')})" if u.get("role") else "") + (f": {u.get('notes')}" if u.get("notes") else "")
            for u in c["test_users"]))
    if c["rules"]:
        lines.append("Rules: " + "; ".join(c["rules"]))
    if not c["confirmed"]:
        lines.append("(No confirmed application profile: test users and sign-in come only from the code below.)")
    if c["example"]:
        lines.append("EXAMPLE OF AN EXISTING TEST OF THIS KIND (copy its style, imports and fixtures):\n" + c["example"])
    return "\n".join(lines)


def summary(c: dict) -> dict:
    """What the reviewer sees on the approval: what the generator was told."""
    return {"fixtures": sorted(c["fixtures"]), "helpers": [h["signature"] for h in c["helpers"]], "routes": len(c["api"]["routes"]),
            "test_users": [u["name"] for u in c["test_users"]], "profile_confirmed": c["confirmed"], "example": bool(c["example"])}
