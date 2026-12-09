"""Type-aware chunking (PDF 7.2): one chunk per story, bug, test case, API endpoint, doc section and code
function, so retrieved results are complete units."""
from __future__ import annotations

import ast
import hashlib
import json
import re
from dataclasses import dataclass, field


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


def api_chunks(spec: dict) -> list[ChunkIn]:
    out = []
    for path, ops in spec.get("paths", {}).items():
        for method, op in ops.items():
            out.append(ChunkIn("api", f"{method.upper()} {path}", f"{method.upper()} {path} — {op.get('summary', '')}",
                               json.dumps(op, ensure_ascii=False, indent=1)[:4000], {"path": path, "method": method}))
    return out


def code_chunks(path: str, content: str, module: str = "") -> list[ChunkIn]:
    out: list[ChunkIn] = []
    if path.endswith(".py"):
        try:
            tree = ast.parse(content)
        except SyntaxError:
            tree = None
        if tree is not None:
            lines = content.splitlines()
            consts = [lines[n.lineno - 1] for n in tree.body if isinstance(n, ast.Assign)
                      and all(isinstance(t, ast.Name) and t.id.isupper() for t in n.targets)]
            if consts:
                out.append(ChunkIn("code", f"{path}::constants", f"{path} constants", "\n".join(consts),
                                   {"path": path, "module": module, "kind": "constants",
                                    "lines": [n.lineno for n in tree.body if isinstance(n, ast.Assign)]}))
            for node in tree.body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    seg = "\n".join(lines[node.lineno - 1: node.end_lineno])
                    out.append(ChunkIn("code", f"{path}::{node.name}", f"{path} · {node.name}", seg[:6000],
                                       {"path": path, "module": module, "symbol": node.name,
                                        "line": node.lineno}))
            if out:
                return out
    lines = content.splitlines()
    for i in range(0, max(1, len(lines)), 80):
        seg = "\n".join(lines[i:i + 80])
        if seg.strip():
            out.append(ChunkIn("code", f"{path}:{i + 1}", f"{path} (lines {i + 1}-{min(i + 80, len(lines))})", seg,
                               {"path": path, "module": module, "line": i + 1}))
    return out
