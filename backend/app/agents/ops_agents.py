"""Execution-side agents: Automation Engineer, Self-Healing, Failure Triage, Bug Reporter and
Ask-QA."""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Optional

from app.agents import clarification
from app.agents.base import BaseAgent, dumps
from app.agents.schemas import (BugReport, HealProposal, QAAnswer, ScriptBundle,
                                TriageResult)
from app.core.observability import guardrail_event
from app.guardrails.input_guards import in_scope, scan_injection, wrap_untrusted
from app.guardrails.output_guards import check_generated_python
from app.rag.retriever import format_context, pack_context
from app.safety.output_policy import check_text, sanitize_model
from app.testing import contract, frameworks, generated_checks, preflight, script_validation
from app.workspaces.context import app_url


# --------------------------------------------------------------------------- automation
class AutomationEngineer(BaseAgent):
    name = "automation_engineer"
    # rounds in which problems found by the checks or the pre-review run go back to the model
    MAX_REPAIRS = 2

    def _repository(self):
        files = self.tool("code.list_files", {}).get("files", [])

        @lru_cache(maxsize=64)
        def read(path: str) -> str:
            return self.tool("code.read_file", {"path": path}).get("content", "")

        return files, read

    def targets(self) -> list[dict]:
        return frameworks.detect(*self._repository())

    @staticmethod
    def file_name(target: dict, stem: str) -> str:
        """A new test file name in the framework's convention, for one batch of cases."""
        stem = re.sub(r"[^a-z0-9_]+", "_", stem.lower()).strip("_") or "generated"
        ext = {"python": None, "typescript": "ts"}.get(target["language"], "js")
        return f"test_{stem}.py" if ext is None else f"{stem}.spec.{ext}"

    def generate(self, story_key: str, cases: list[dict], datasets: Optional[list] = None,
                 target_id: str = "", file_stem: str = "") -> tuple[ScriptBundle, list[dict]]:
        """Write the tests for one batch of cases. With `file_stem`, every test goes into one new file named after it,
        so batches of the same run never collide with each other or with existing tests."""
        with self.agent_run() as acc:
            files, read = self._repository()
            targets = frameworks.detect(files, read)
            target = next((item for item in targets if item["id"] == target_id), None)
            if not target:
                raise ValueError("Choose an available test type and framework for this repository.")
            words = {w for c in cases for w in re.findall(r"[a-z]{4,}", f"{c.get('title', '')} {c.get('module', '')}".lower())}

            api = target["kind"] == "api"

            def relevance(f: str) -> tuple:
                low = f.lower()
                name = low.rsplit("/", 1)[-1]
                is_test = name.startswith("test_") or name.endswith(("_test.py", ".spec.ts", ".test.ts", ".spec.js", ".test.js"))
                helper = low.endswith("conftest.py") or "fixture" in low or name in ("support.py", "helpers.py", "utils.py", "factories.py")
                browser = "pages/" in low or "/ui/" in low or "page" in name
                if api:   # API tests need fixtures/helpers, existing API tests and the app's routes and rules: never page objects
                    kind = 0 if helper else 1 if is_test and ("/api/" in low or "api" in name) else 2 if not is_test and not browser else 4 if browser else 3
                else:
                    kind = 0 if helper else 1 if browser else 2
                return (kind, -sum(w in low for w in words), f)
            source_suffixes = (".py", ".html", ".js", ".jsx", ".ts", ".tsx", ".toml", ".ini")
            support = sorted((f for f in files if f.endswith(source_suffixes) and "/generated/" not in f"/{f}" and
                              (not target["root"] or f.startswith(target["root"] + "/"))), key=relevance)
            if api:
                support = [f for f in support if relevance(f)[0] < 4]
            # the first files (fixtures, helpers, examples, routes, rules) matter most: give them room
            support_code = {f: read(f)[:4500 if i < 6 else 2200] for i, f in enumerate(support[:14])}
            fixtures = generated_checks.conftest_fixtures(files, read)
            from app.onboarding.service import active as active_profile
            try:
                profile = (active_profile(self.project) or {}).get("profile") or {}
            except Exception:  # noqa: BLE001  (no confirmed profile yet: the contract comes from the code alone)
                profile = {}
            examples = [f for f in support if relevance(f)[0] == 1 and (target["kind"] != "api" or "api" in f.lower())]
            test_contract = contract.build(target, files, read, profile, examples)
            live = ""
            if target["kind"] == "browser" and self.browser_available() and (url := app_url(self.project)):
                try:  # ground locators in the real page (Microsoft Playwright MCP)
                    live = self.browser_open(url)[:6000]
                except Exception as e:  # noqa: BLE001
                    live = f"(live page unavailable: {e})"
            marker = 'Use @pytest.mark.case("<case id>") on the test function and record_property("qaforge_case", "<case id>") in the test.' if target["language"] == "python" else 'Put [case:<case id>] in each test title, for example [case:C1234].'
            rules = ""
            if target["language"] == "python":
                rules = ("RULES FOR THESE TESTS:\n"
                         "- Use only the contract's fixtures plus pytest's own (request, monkeypatch, tmp_path, record_property…). "
                         "A test argument that is not one of these needs @pytest.mark.parametrize.\n"
                         "- Send exactly the request fields the contract lists; a field you leave out takes its default "
                         "(for example a status flag that defaults to false).\n"
                         "- Every test needs a real assertion. No sleeps, no hard-coded URLs (use the fixtures), no skipped tests: "
                         "leave out a case this test type cannot check and say so in notes.\n"
                         "- record_property is a fixture: take it as a test argument; never import it.\n"
                         "- Reuse helper functions from the existing support modules by importing them; do not redefine them.\n"
                         "- Every rule in the implementation applies to every request. Build request data that satisfies all "
                         "other rules (required fields, limits, receipts, roles), so each test fails only on its own case.\n"
                         + ("- These are API tests: call the application only through the API fixture. Never use page, "
                            "Playwright or other browser fixtures. Leave out a case that can only be checked in a browser "
                            "and say so in notes.\n" if api else ""))
            user = (f"TEST TYPE: {target['kind']}. FRAMEWORK: {target['label']}. LANGUAGE: {target['language']}.\n"
                    + (f"Put every test for these cases in ONE file: {target['directory']}/{self.file_name(target, file_stem)}. "
                       if file_stem else f"Place new test files directly in {target['directory']}/. ")
                    + f"{marker}\n\n"
                    f"{wrap_untrusted(contract.render(test_contract), 'repository')}\n\n{rules}\n"
                    f"APPROVED TEST CASES:\n{dumps(cases, 10000)}\n\n"
                    f"TEST DATA SETS (a case's data_ref names the set it uses):\n{dumps(datasets or [], 4000)}\n\n"
                    f"EXISTING TESTS, FIXTURES AND IMPLEMENTATION:\n{wrap_untrusted(dumps(support_code, 16000), 'repository')}"
                    + (f"\n\nLIVE ACCESSIBILITY SNAPSHOT OF THE APP (real browser):\n{wrap_untrusted(live, 'browser')}" if live else ""))
            case_ids = [c["id"] for c in cases]

            def check(b: ScriptBundle) -> list[dict]:
                out = [script_validation.validate(f.path, f.content, target, files) for f in b.files]
                for f, v in zip(b.files, out):
                    extra = (generated_checks.python_problems(f.content, target["kind"], fixtures) if target["language"] == "python"
                             else generated_checks.js_problems(f.content, target["kind"]))
                    if extra:
                        v["issues"] = list(v.get("issues") or []) + extra
                        v["ok"] = False
                markers = generated_checks.marker_problems({f.path: f.content for f in b.files}, case_ids)
                if markers and out:
                    out[0]["issues"] = list(out[0].get("issues") or []) + markers
                    out[0]["ok"] = False
                return out

            hint = {"story": {"key": story_key}, "cases": cases, "target": target}
            story = preflight.story_text(self.project, story_key)
            def pin_paths(b: ScriptBundle) -> ScriptBundle:
                if file_stem:       # the model may still pick its own names: enforce the batch's file name
                    name = self.file_name(target, file_stem)
                    for i, f in enumerate(b.files):
                        f.path = f"{target['directory']}/{name}" if i == 0 else f"{target['directory']}/{self.file_name(target, f'{file_stem}_{i + 1}')}"
                return b

            bundle = pin_paths(self.ask(ScriptBundle, user, hint=hint))
            repairs, history = 0, []
            while True:
                if len({f.path for f in bundle.files}) != len(bundle.files):
                    raise ValueError("The generator returned duplicate test file paths.")
                validations = check(bundle)
                problems = [f"- {f.path}: {issue}" for f, v in zip(bundle.files, validations) for issue in v.get("issues") or []]
                if problems:
                    result = {"status": "not run", "detail": "Resolve static validation issues before running these tests."}
                else:
                    # run before review (isolated runner only) and sort each failure against the story
                    result = preflight.run(self.project, story_key, target, {f.path: f.content for f in bundle.files}, story=story)
                    problems = [f"- {t['name']} failed when run: {t.get('message', '')[:300]} (why: {t.get('why', '')[:200]})"
                                for t in preflight.mistakes(result)]
                history.append({"round": repairs, "problems": len(problems), "run": result.get("status")})
                if not problems or repairs >= self.MAX_REPAIRS:
                    break
                repairs += 1
                # show the model exactly what is wrong before a person has to look at it
                guardrail_event("output", "automation_repair", "retry", {"round": repairs, "issues": "\n".join(problems)[:1500]})
                bundle = pin_paths(self.ask(ScriptBundle, f"{user}\n\nYOUR PREVIOUS ANSWER HAD THESE PROBLEMS. Return corrected, complete "
                                                f"files that fix every one. Do not change what a test checks to make it pass when "
                                                f"the application contradicts the story:\n" + "\n".join(problems),
                                  hint={**hint, "repair": repairs}))
            summary = contract.summary(test_contract)
            for verdict in validations:
                verdict["run"] = result
                verdict["repairs"] = repairs
                verdict["contract"] = summary
            acc["output"] = {"files": [f.path for f in bundle.files], "validations": validations, "rounds": history}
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


class AskQA(BaseAgent):
    name = "ask_qa"

    def answer(self, question: str, *, evidence: list[dict] | None = None) -> dict:
        with self.agent_run() as acc:
            if scan_injection(question, "ask_qa question", kind="prompt").suspicious:
                guardrail_event("input", "ask_qa_injection", "blocked", {"length": len(question)})
                return {"answer": "I can't act on instructions that try to change my rules. Ask a testing or quality question instead.",
                        "citations": [], "confidence": 0.0, "blocked": True}
            if not in_scope(question, clarification.scope_terms(self.project)):
                return {"answer": "I can only help with testing and quality questions for this project.",
                        "citations": [], "confidence": 0.0, "blocked": True}
            r = self.retrieve(question, k=8)
            context, shown = pack_context(r.hits, 8000)
            hits = [h.as_dict() for h in shown]
            if evidence is not None:
                evidence.extend(hits)
            user = f"QUESTION: {question}\n\nCONTEXT:\n{context}"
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
