"""Type-aware chunking (PDF 7.2): one chunk per story, bug, test case, API endpoint, doc section and code
function, so retrieved results are complete units."""
from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, field

import yaml


@dataclass
class ChunkIn:
    source_type: str
    source_id: str
    title: str
    body: str
    meta: dict = field(default_factory=dict)
    acl: str = "project"

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(f"{self.title}\n{self.body}\n{json.dumps(self.meta, sort_keys=True)}".encode()).hexdigest()


def story_chunk(issue: dict) -> ChunkIn:
    acs = "\n".join(f"{a['id']}: {a['text']}" for a in issue.get("acceptance_criteria", []))
    body = f"{issue.get('description', '')}\nAcceptance criteria:\n{acs}".strip()
    return ChunkIn("story", issue["key"], f"{issue['key']} {issue['summary']}", body,
                   {"status": issue.get("status"), "module": issue.get("module", "")})


def bug_chunk(issue: dict) -> ChunkIn:
    return ChunkIn("bug", issue["key"], f"{issue['key']} {issue['summary']}", issue.get("description", ""),
                   {"status": issue.get("status"), "module": issue.get("module", ""), "priority": issue.get("priority")})


def testcase_chunk(case: dict) -> ChunkIn:
    steps = "\n".join(case.get("steps", []) if isinstance(case.get("steps"), list) else [str(case.get("steps"))])
    body = f"Steps:\n{steps}\nExpected: {case.get('expected', '')}"
    return ChunkIn("test_case", case["id"], case["title"], body,
                   {"module": case.get("module", ""), "priority": case.get("priority"), "origin": case.get("source")})


def doc_chunks(page: dict) -> list[ChunkIn]:
    parts = re.split(r"\n(?=#{1,3} )", page.get("body", ""))
    out = []
    for i, part in enumerate(p for p in parts if p.strip()):
        heading = part.strip().splitlines()[0].lstrip("# ").strip()
        out.append(ChunkIn("doc", f"{page['id']}#{i}", f"{page['title']} — {heading}", part.strip(),
                           {"page": page["id"]}))
    return out


_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
MAX_ENDPOINTS = 400


def api_chunks(path: str, content: str) -> list[ChunkIn]:
    """One chunk per endpoint of an OpenAPI or Swagger file; [] when the file is not one."""
    try:
        spec = yaml.safe_load(content)                  # JSON is YAML too
    except (yaml.YAMLError, RecursionError):
        return []
    if not isinstance(spec, dict) or not (spec.get("openapi") or spec.get("swagger")) or not isinstance(spec.get("paths"), dict):
        return []
    out: list[ChunkIn] = []
    for route, item in spec["paths"].items():
        if not isinstance(item, dict):
            continue
        for method in _METHODS:
            op = item.get(method)
            if not isinstance(op, dict) or len(out) >= MAX_ENDPOINTS:
                continue
            lines = [str(op.get("description") or "")]
            params = [x for x in [*(item.get("parameters") or []), *(op.get("parameters") or [])] if isinstance(x, dict) and x.get("name")]
            if params:
                lines.append("Parameters: " + "; ".join(
                    f"{x['name']} ({x.get('in', '?')}, {'required' if x.get('required') else 'optional'}"
                    f"{', ' + str((x.get('schema') or {}).get('type') or x.get('type')) if (x.get('schema') or x.get('type')) else ''})" for x in params))
            if op.get("requestBody"):
                lines.append("Request body:\n" + yaml.safe_dump(op["requestBody"], default_flow_style=False)[:2000])
            if isinstance(op.get("responses"), dict):
                lines.append("Responses: " + "; ".join(f"{code} {(r or {}).get('description', '') if isinstance(r, dict) else ''}"
                                                       for code, r in op["responses"].items()))
            name = f"{method.upper()} {route}"
            out.append(ChunkIn("api", f"{path}#{name}"[:200], f"{name} · {op.get('summary') or path}"[:300],
                               "\n".join(x for x in lines if x)[:6000], {"path": path}))
    return out


_ROUTE = re.compile(r"@\w+(?:\.\w+)*\.(?:get|post|put|patch|delete|route|websocket|api_route)\s*\(|\b(?:app|router)\.(?:get|post|put|patch|delete)\s*\(\s*['\"]/")
_AUTH = re.compile(r"(?i)\b\w*(?:authori[sz]|authenticat|permission|require_role|require_auth|login_required|current_user|check_access|csrf|jwt|api_key)\w*")
_VALIDATION = re.compile(r"raise\s+\w*(?:ValueError|ValidationError|HTTPException|Invalid\w*|BadRequest)|\b(?:Field|Query|Path)\s*\([^)]*\b(?:ge|le|gt|lt|min_length|max_length|pattern)\s*=|@(?:field_|model_)?validator|\.(?:fullmatch|match)\s*\(|throw new \w*(?:Validation|Range|Type)?Error")


def code_kinds(segment: str) -> list[str]:
    """What a piece of code does, as far as a tester cares: exposes a route, validates input, checks who is calling."""
    return [name for name, pat in (("route", _ROUTE), ("validation", _VALIDATION), ("auth", _AUTH)) if pat.search(segment)]


def _symbol_chunk(path: str, module: str, symbol: str, lines: list[str], start: int, end: int) -> ChunkIn:
    seg = "\n".join(lines[start - 1:end])
    kinds = code_kinds(seg)
    tag = f" [{', '.join(kinds)}]" if kinds else ""
    return ChunkIn("code", f"{path}::{symbol}", f"{path}:{start}-{end} · {symbol}{tag}", seg[:6000],
                   {"path": path, "module": module, "symbol": symbol, "line": start, "end_line": end, "kinds": kinds})


def _python_chunks(path: str, content: str, module: str) -> list[ChunkIn]:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []
    lines = content.splitlines()
    out: list[ChunkIn] = []
    consts = [n for n in tree.body if isinstance(n, ast.Assign)
              and all(isinstance(t, ast.Name) and t.id.isupper() for t in n.targets)]
    if consts:
        out.append(ChunkIn("code", f"{path}::constants", f"{path} constants", "\n".join(lines[n.lineno - 1] for n in consts),
                           {"path": path, "module": module, "kind": "constants", "line": consts[0].lineno,
                            "end_line": consts[-1].end_lineno, "lines": [n.lineno for n in consts]}))
    defs = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    for node in tree.body:
        if not isinstance(node, defs):
            continue
        start = min([node.lineno, *[d.lineno for d in node.decorator_list]])     # the route decorator belongs to the function
        out.append(_symbol_chunk(path, module, node.name, lines, start, node.end_lineno))
        if isinstance(node, ast.ClassDef):
            for sub_node in node.body:
                if isinstance(sub_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    s = min([sub_node.lineno, *[d.lineno for d in sub_node.decorator_list]])
                    out.append(_symbol_chunk(path, module, f"{node.name}.{sub_node.name}", lines, s, sub_node.end_lineno))
    return out


_JS_START = re.compile(r"^\s*(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function\s+(\w+)|class\s+(\w+)|(?:const|let)\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>)"
                       r"|^\s*(?:app|router)\.(get|post|put|patch|delete)\s*\(\s*['\"]([^'\"]+)")


def _js_chunks(path: str, content: str, module: str) -> list[ChunkIn]:
    lines = content.splitlines()
    starts: list[tuple[int, str]] = []
    for i, line in enumerate(lines, 1):
        m = _JS_START.match(line)
        if m and (len(line) - len(line.lstrip()) == 0 or m.group(4)):
            starts.append((i, m.group(1) or m.group(2) or m.group(3) or f"{m.group(4).upper()} {m.group(5)}"))
    out = []
    for n, (start, name) in enumerate(starts):
        end = (starts[n + 1][0] - 1) if n + 1 < len(starts) else len(lines)
        out.append(_symbol_chunk(path, module, name, lines, start, end))
    return out


def code_chunks(path: str, content: str, module: str = "") -> list[ChunkIn]:
    """One chunk per function, method, class or route, with its line range. Files with no such structure are cut
    into 80-line blocks."""
    out = _python_chunks(path, content, module) if path.endswith(".py") else \
        _js_chunks(path, content, module) if path.endswith((".js", ".jsx", ".ts", ".tsx", ".mjs")) else []
    if out:
        return out
    lines = content.splitlines()
    for i in range(0, max(1, len(lines)), 80):
        seg = "\n".join(lines[i:i + 80])
        if seg.strip():
            end = min(i + 80, len(lines))
            out.append(ChunkIn("code", f"{path}:{i + 1}", f"{path} (lines {i + 1}-{end})", seg,
                               {"path": path, "module": module, "line": i + 1, "end_line": end, "kinds": code_kinds(seg)}))
    return out
