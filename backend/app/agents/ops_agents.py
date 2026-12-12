"""Execution-side agents: Automation Engineer, Self-Healing, Failure Triage, Bug Reporter, Impact Analyzer,
Insights and Ask-QA."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Optional

from app.agents import clarification
from app.agents.base import BaseAgent, dumps
from app.agents.schemas import (BugReport, HealProposal, ImpactResult, InsightsReport, QAAnswer, ScriptBundle,
                                TriageResult)
from app.core.observability import guardrail_event, span
from app.guardrails.input_guards import in_scope, scan_injection, wrap_untrusted
from app.guardrails.output_guards import check_generated_python
from app.rag.retriever import format_context
from app.safety.output_policy import check_text, sanitize_model
from app.testing import frameworks, script_validation
from app.workspaces.context import app_url


# --------------------------------------------------------------------------- automation
class AutomationEngineer(BaseAgent):
    name = "automation_engineer"

    def _repository(self):
        files = self.tool("code.list_files", {}).get("files", [])

        @lru_cache(maxsize=64)
        def read(path: str) -> str:
            return self.tool("code.read_file", {"path": path}).get("content", "")

        return files, read

    def targets(self) -> list[dict]:
        return frameworks.detect(*self._repository())

    def generate(self, story_key: str, cases: list[dict], datasets: Optional[list] = None,
                 target_id: str = "") -> tuple[ScriptBundle, list[dict]]:
        with self.agent_run() as acc:
            files, read = self._repository()
            targets = frameworks.detect(files, read)
            target = next((item for item in targets if item["id"] == target_id), None)
            if not target:
                raise ValueError("Choose an available test type and framework for this repository.")
            words = {w for c in cases for w in re.findall(r"[a-z]{4,}", f"{c.get('title', '')} {c.get('module', '')}".lower())}

            def relevance(f: str) -> tuple:
                low = f.lower()
                kind = 0 if low.endswith("conftest.py") or "fixture" in low else 1 if "pages/" in low or "page" in low else 2
                return (kind, -sum(w in low for w in words), f)
            source_suffixes = (".py", ".html", ".js", ".jsx", ".ts", ".tsx", ".toml", ".ini")
            support = sorted((f for f in files if f.endswith(source_suffixes) and
                              (not target["root"] or f.startswith(target["root"] + "/"))), key=relevance)
            support_code = {f: read(f)[:2200] for f in support[:12]}
            live = ""
            if target["kind"] == "browser" and self.browser_available() and (url := app_url(self.project)):
                try:  # ground locators in the real page (Microsoft Playwright MCP)
                    live = self.browser_open(url)[:6000]
                except Exception as e:  # noqa: BLE001
                    live = f"(live page unavailable: {e})"
            marker = 'Use @pytest.mark.case("<case id>") on the test function and record_property("qaforge_case", "<case id>") in the test.' if target["language"] == "python" else 'Put [case:<case id>] in each test title, for example [case:C1234].'
            user = (f"TEST TYPE: {target['kind']}. FRAMEWORK: {target['label']}. LANGUAGE: {target['language']}.\n"
                    f"Place new test files directly in {target['directory']}/. {marker}\n\n"
                    f"APPROVED TEST CASES:\n{dumps(cases, 10000)}\n\n"
                    f"TEST DATA SETS (a case's data_ref names the set it uses):\n{dumps(datasets or [], 4000)}\n\n"
                    f"EXISTING TESTS, FIXTURES AND IMPLEMENTATION:\n{wrap_untrusted(dumps(support_code, 16000), 'repository')}"
                    + (f"\n\nLIVE ACCESSIBILITY SNAPSHOT OF THE APP (real browser):\n{wrap_untrusted(live, 'browser')}" if live else ""))
            bundle = self.ask(ScriptBundle, user, hint={"story": {"key": story_key}, "cases": cases, "target": target})
            paths = {f.path for f in bundle.files}
            validations = [script_validation.validate(f.path, f.content, target, files) for f in bundle.files]
            if len(paths) != len(bundle.files):
                raise ValueError("The generator returned duplicate test file paths.")
            from app.testing.isolated_runner import run_tests

            if validations and all(item["ok"] for item in validations):
                result = run_tests(self.project, target, {f.path: f.content for f in bundle.files})
            else:
                result = {"status": "not run", "detail": "Resolve static validation issues before running these tests."}
            for verdict in validations:
                verdict["run"] = result
            acc["output"] = {"files": [f.path for f in bundle.files], "validations": validations}
            return bundle, validations



class SelfHealing(BaseAgent):
    name = "self_healing"

    @staticmethod
    def candidates(dom_before: str, dom_after: str, old_locator: str) -> list[dict]:
        """Find the element the old locator pointed at (by id in the old DOM), then the element in the new DOM
        with the same text/role. Return stable locator candidates, best first."""
        old_id = old_locator.lstrip("#")
        m = re.search(rf"<(\w+)[^>]*id=\"{re.escape(old_id)}\"[^>]*>(.*?)</\1>", dom_before or "", re.S)
        text = m.group(2).strip() if m else ""
        tag = m.group(1) if m else "button"
        out = []
        for em in re.finditer(rf"<{tag}([^>]*)>(.*?)</{tag}>", dom_after or "", re.S):
            attrs, inner = em.group(1), re.sub(r"<[^>]+>", "", em.group(2)).strip()
            if text and inner != text:
                continue
            if not text and tag == "button" and "submit" not in (attrs + inner).lower() and len(out) > 0:
                continue  # no old DOM: keep the first button and any submit-like buttons
            tid = re.search(r'data-testid="([^"]+)"', attrs)
            if tid:
                out.append({"locator": f"[data-testid='{tid.group(1)}']", "strategy": "test_id", "text": inner})
            out.append({"locator": f"role=button[name='{inner}']", "strategy": "role", "text": inner})
            nid = re.search(r'id="([^"]+)"', attrs)
            if nid:
                out.append({"locator": f"#{nid.group(1)}", "strategy": "css", "text": inner})
        return out

    def propose(self, evidence: dict) -> tuple[HealProposal, Optional[dict]]:
        with self.agent_run() as acc:
            loc = re.search(r'locator\(\\?"([^"\\]+)\\?"\)', evidence.get("error", "") + evidence.get("log_tail", ""))
            if not loc:
                raise ValueError("The error log does not name the locator that failed, so QAForge cannot fix it. Nothing was changed.")
            old = loc.group(1)
            hits = self.tool("code.search", {"pattern": re.escape(old)}).get("hits", [])
            # only test code can be healed; prefer page objects, where locators should live
            hits = [h for h in hits if h["file"].endswith(".py") and h["file"].startswith("tests/")]
            hits.sort(key=lambda h: 0 if "/pages/" in h["file"] else 1)
            if not hits:
                raise ValueError(f"Locator {old} not found in test code; cannot self-heal")
            file = hits[0]["file"]
            code = self.tool("code.read_file", {"path": file}).get("content", "")
            dom_after = evidence.get("dom_after") or ""
            live_note = ""
            live_open = False
            if self.browser_available() and (url := app_url(self.project)):
                try:  # real browser: read the live DOM if CI didn't archive one
                    self.browser_open(url)
                    live_open = True
                    if not dom_after:
                        dom_after = self.browser_eval("() => document.body.outerHTML")[:20000]
                        live_note = "current DOM captured from the live app with Playwright MCP"
                except Exception as e:  # noqa: BLE001
                    live_note = f"live browser unavailable: {e}"
            evidence = {**evidence, "dom_after": dom_after}
            cands = self.candidates(evidence.get("dom_before") or "", dom_after, old)
            if live_open and cands:
                for c in cands:  # verify each candidate matches exactly one element on the live page
                    if c["strategy"] in ("test_id", "css"):
                        sel = c["locator"].replace('"', '\\"')
                        try:
                            c["live_matches"] = int(re.findall(r"-?\d+", self.browser_eval(
                                f'() => document.querySelectorAll("{sel}").length') or "0")[0])
                        except Exception:  # noqa: BLE001
                            c["live_matches"] = None
                cands.sort(key=lambda c: 0 if c.get("live_matches") == 1 else 1)
            user = (f"FAILED LOCATOR: {old}\nERROR: {evidence.get('error')}\n\n"
                    f"LAST PASSING DOM:\n{wrap_untrusted(evidence.get('dom_before') or '', 'dom_before')}\n\n"
                    f"CURRENT DOM:\n{wrap_untrusted(evidence.get('dom_after') or '', 'dom_after')}\n\n"
                    f"PAGE OBJECT {file}:\n{wrap_untrusted(code, 'repository')}\n\nCANDIDATES (heuristic"
                    f"{', live_matches = elements matched on the real page' if live_open else ''}): {dumps(cands)}"
                    + (f"\nNOTE: {live_note}" if live_note else ""))
            prop = self.ask(HealProposal, user, hint={"file": file, "old_locator": old,
                                                      "candidate": cands[0] if cands else None})
            patch = None
            # the locator is pasted into Python source between double quotes: refuse anything that could end the string
            if prop.old_locator in code and not re.search(r'["\\\r\n]', prop.new_locator):
                new_code = code.replace(f"'{prop.old_locator}'", f'"{prop.new_locator}"').replace(
                    f'"{prop.old_locator}"', f'"{prop.new_locator}"')
                checks = check_generated_python(new_code, file)
                import difflib
                diff = "".join(difflib.unified_diff(code.splitlines(True), new_code.splitlines(True),
                                                    fromfile=f"a/{file}", tofile=f"b/{file}"))
                patch = {"path": file, "content": new_code, "diff": diff, "checks": checks}
            acc["output"] = {"proposal": prop.model_dump(), "has_patch": patch is not None}
            return prop, patch


# ------------------------------------------------------------------------------- triage
class FailureTriage(BaseAgent):
    name = "failure_triage"

    def collect(self, ci_run_id: str, test: str) -> dict:
        ev = self.tool("ci.get_test_evidence", {"run_id": ci_run_id, "test": test})
        hist_args = {"test": test, **({"run_id": ci_run_id} if "gha:" in ci_run_id else {})}
        hist = {"history": ev["history"]} if "history" in ev else self.try_tool("ci.get_test_history", hist_args, {}) or {}
        commit = ev.get("commit", "")
        head = commit if re.fullmatch(r"[a-fA-F0-9]{7,64}", commit or "") else "HEAD"
        diff = self.try_tool("code.get_diff", {"base": f"{head}~1", "head": head}, {}) or {}
        commits = self.try_tool("code.recent_commits", {"limit": 3}, {}) or {}
        return {"ci_run_id": ci_run_id, "test": ev.get("test", test), "error": ev.get("error", ""), "log_tail": ev.get("log_tail", ""),
                "retries": ev.get("retries"), "history": hist.get("history", ev.get("history", [])),
                "dom_before": ev.get("dom_before"), "dom_after": ev.get("dom_after"),
                "changed_files": diff.get("files", []), "diff": (diff.get("diff") or "")[:5000],
                "commits": commits.get("commits", []), "screenshot": ev.get("screenshot")}

    def classify(self, evidence: dict) -> TriageResult:
        with self.agent_run() as acc:
            related = self.retrieve(f"{evidence['test']} {evidence['error'][:200]}", scopes=["bug", "code"], k=5)
            user = (f"FAILED TEST: {evidence['test']} in {evidence['ci_run_id']}\n"
                    f"{wrap_untrusted(dumps({k: evidence[k] for k in ('error', 'log_tail', 'retries', 'history', 'changed_files', 'commits')}), 'ci')}\n\n"
                    f"DOM CHANGED: {bool(evidence.get('dom_before') and evidence.get('dom_after') and evidence['dom_before'] != evidence['dom_after'])}\n\n"
                    f"CODE DIFF (last commit):\n{wrap_untrusted(evidence.get('diff', '')[:4000], 'git')}\n\n"
                    f"RELATED BUGS / CODE:\n{format_context(related.hits, 4000)}")
            res = self.ask(TriageResult, user, hint=evidence)
            acc["output"] = res.model_dump()
            return res


class BugReporter(BaseAgent):
    name = "bug_reporter"

    def draft(self, evidence: dict, triage: dict, requirement: Optional[str] = None) -> BugReport:
        with self.agent_run() as acc:
            sims = self.retrieve(f"{evidence['test']} {evidence['error']}", scopes=["bug"], k=5)
            dup = None
            if sims.hits:
                from app.agents.design_agents import _tokens
                probe = _tokens(f"{evidence['test'].replace('_', ' ')} {evidence['error']}")

                def overlap(h) -> float:
                    return len(probe & _tokens(h.title + " " + h.body)) / (len(probe) or 1)
                scored = sorted(((overlap(h), h) for h in sims.hits), key=lambda x: -x[0])
                score, top = scored[0]
                dup = {"key": top.source_id, "title": top.title, "status": (top.meta or {}).get("status"),
                       "score": round(score, 2)}
            err = evidence.get("error", "") + " " + evidence.get("log_tail", "")
            m = re.search(r"expected .*?'([^']+)' but got '([^']+)'", err)
            m2 = re.search(r"assert '([^']+)' == '([^']+)'", err)   # pytest: assert <actual> == <expected>
            actual = (f"Got {m.group(2)} (expected {m.group(1)})" if m
                      else f"Got {m2.group(1)} (expected {m2.group(2)})" if m2 else None)
            user = (f"TRIAGE: {dumps(triage)}\n\nEVIDENCE:\n{wrap_untrusted(dumps({k: evidence.get(k) for k in ('test', 'ci_run_id', 'error', 'log_tail', 'history', 'changed_files', 'commits')}), 'ci')}\n\n"
                    f"CODE DIFF:\n{wrap_untrusted(evidence.get('diff', '')[:3000], 'git')}\n\n"
                    f"SIMILAR EXISTING BUGS:\n{format_context(sims.hits, 3000)}\n\nRELATED REQUIREMENT: {requirement}")
            rep = self.ask(BugReport, user, hint={"duplicate_candidate": dup, "actual": actual,
                                                  "evidence_refs": [f"{evidence['ci_run_id']}/{evidence['test']}/log",
                                                                    f"{evidence['ci_run_id']}/{evidence['test']}/screenshot",
                                                                    "git diff HEAD~1..HEAD"],
                                                  "requirement": requirement})
            sanitize_model(rep, ("title", "summary", "expected", "actual", "environment", "suspected_area",
                                 "duplicate_reason", "steps_to_reproduce", "evidence"), "bug_report")
            acc["output"] = rep.model_dump()
            return rep


# ------------------------------------------------------------------------------ impact
class ImpactAnalyzer(BaseAgent):
    name = "impact_analyzer"

    def analyse(self, base: str = "HEAD~1", head: str = "HEAD") -> tuple[ImpactResult, dict]:
        with self.agent_run() as acc:
            diff = self.tool("code.get_diff", {"base": base, "head": head})
            files = diff.get("files", [])
            from app.rag.ingest import module_map
            mm = module_map(self.project)
            modules, candidates = [], []
            for mod, cfg in (mm.get("modules") or {}).items():
                if any(f.startswith(p) for f in files for p in cfg.get("paths", [])):
                    modules.append(mod)
                    for t in cfg.get("tests", []):
                        candidates.append({"test": t, "reason": f"Covers {mod} (changed)", "risk": "medium"})
            for mod in modules:
                bugs = self.retrieve(f"{mod} bug regression", scopes=["bug"], k=5)
                for b in bugs.hits:
                    if (b.meta or {}).get("module") == mod:
                        for t in (mm["modules"][mod].get("regression_for_bugs") or {}).get(b.source_id, []):
                            candidates.append({"test": t, "reason": f"Regression for {b.source_id}", "risk": "high"})
            seen, uniq = set(), []
            for c in candidates:
                if c["test"] not in seen:
                    seen.add(c["test"])
                    uniq.append(c)
            user = (f"CHANGED FILES: {files}\nMODULES: {modules}\nDIFF:\n{wrap_untrusted(diff.get('diff', '')[:5000], 'git')}\n\n"
                    f"CANDIDATE TESTS: {dumps(uniq)}")
            res = self.ask(ImpactResult, user, hint={"changed_files": files, "modules": modules, "candidates": uniq})
            all_tests = sorted({t for cfg in (mm.get("modules") or {}).values() for t in cfg.get("tests", [])})
            acc["output"] = res.model_dump()
            return res, {"changed_files": files, "all_tests": all_tests}


# ----------------------------------------------------------------------------- insights
class Insights(BaseAgent):
    name = "insights"

    def report(self, metrics: dict) -> InsightsReport:
        with self.agent_run() as acc:
            res = self.ask(InsightsReport, f"METRICS: {dumps(metrics)}", hint={"metrics": metrics})
            acc["output"] = res.model_dump()
            return res


class AskQA(BaseAgent):
    name = "ask_qa"

    def answer(self, question: str) -> dict:
        with self.agent_run() as acc:
            if scan_injection(question, "ask_qa question", kind="prompt").suspicious:
                guardrail_event("input", "ask_qa_injection", "blocked", {"length": len(question)})
                return {"answer": "I can't act on instructions that try to change my rules. Ask a testing or quality question instead.",
                        "citations": [], "confidence": 0.0, "blocked": True}
            if not in_scope(question, clarification.scope_terms()):
                return {"answer": "I can only help with testing and quality questions for this project.",
                        "citations": [], "confidence": 0.0, "blocked": True}
            r = self.retrieve(question, k=8)
            hits = [h.as_dict() for h in r.hits]
            user = f"QUESTION: {question}\n\nCONTEXT:\n{format_context(r.hits, 8000)}"
            res = self.ask(QAAnswer, user, hint={"chunks": hits})
            valid = {h["source_id"] for h in hits}
            bad = [c for c in res.citations if c not in valid]
            if bad:
                guardrail_event("output", "citations_required", "flagged", {"invalid": bad})
            res.citations = [c for c in res.citations if c in valid]
            if not res.citations:
                res.confidence = min(res.confidence, 0.3)
            chk = check_text(res.answer, "ask_qa.answer")
            res.answer = chk.text
            if not chk.ok:
                res.confidence = min(res.confidence, 0.3)
            out = {**res.model_dump(), "sources": [{"id": h["source_id"], "title": h["title"], "type": h["source_type"]}
                                                   for h in hits[:6]], "degraded": r.degraded}
            acc["output"] = out
            return out
