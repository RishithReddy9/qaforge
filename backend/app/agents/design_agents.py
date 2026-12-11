"""Story → test cases agents: Requirements Analyst, Test Designer (conditions + cases), Test Data, Critic."""
from __future__ import annotations

import re
from typing import Optional

from app.agents.base import BaseAgent, dumps
from app.services import story_code
from app.agents import clarification
from app.agents.nfr_checks import nfr_standard_checks
from app.core.observability import guardrail_event
from app.agents.schemas import (AnalysisReport, Condition, ConditionSet, CritiqueReport, ResolutionBatch, TestCaseSet,
                                TestDataBundle)
from app.llm.gateway import AgentBudgetExceeded, gateway
from app.safety.agent_limits import AgentDisabled
from app.guardrails.input_guards import scan_injection, wrap_untrusted
from app.guardrails.output_guards import check_grounding
from app.safety import azure_guardrails
from app.memory.service import recent_episodes, team_memory
from app.rag.retriever import format_context

CONST_RE = re.compile(r"^\s*([A-Z][A-Z0-9_]{2,})\s*=\s*(.+?)\s*(?:#.*)?$")


def extract_code_facts(code_hits: list[dict]) -> dict:
    """Constants found in code chunks (limits, thresholds, flags) with their source reference."""
    facts: dict = {}
    for h in code_hits:
        for line in h["body"].splitlines():
            m = CONST_RE.match(line)
            if m:
                facts[m.group(1)] = m.group(2).strip("'\"")
                facts[f"{m.group(1)}_ref"] = h["source_id"].split("::")[0]
    return facts


def code_snippets(code_hits: list[dict], max_chars: int = 7000) -> tuple[str, list[dict]]:
    """The retrieved code with file and line numbers, plus the list of what was shown (to check citations against)."""
    blocks, shown, used = [], [], 0
    for h in code_hits:
        m = h.get("meta") or {}
        if not m.get("path") or not m.get("line"):
            continue
        body = h["body"].splitlines()
        start = int(m["line"])
        end = int(m.get("end_line") or start + len(body) - 1)
        if m.get("kind") == "constants":
            numbered = "\n".join(f"{n:>4} | {text}" for n, text in zip(m.get("lines") or [], body))
        else:
            numbered = "\n".join(f"{start + i:>4} | {text}" for i, text in enumerate(body))
        ref = f"{m['path']}:{start}-{end}"
        block = f"### {ref}" + (f" ({m['symbol']})" if m.get("symbol") else "") + (f" [{', '.join(m['kinds'])}]" if m.get("kinds") else "") + f"\n{numbered}"
        if used + len(block) > max_chars:
            continue
        used += len(block)
        blocks.append(block)
        shown.append({"ref": ref, "path": m["path"], "start_line": start, "end_line": end, "symbol": m.get("symbol", "")})
    return "\n\n".join(blocks), shown


def valid_code_refs(refs: list[str], shown: list[dict]) -> list[str]:
    """Keep only citations of code the designer was actually shown (a model can invent plausible file names)."""
    out: list[str] = []
    for ref in refs:
        text = str(ref).strip()
        m = re.match(r"^(?P<path>[^:]+?)(?:::(?P<symbol>[\w.]+)|:(?P<start>\d+)(?:\s*-\s*(?P<end>\d+))?)?$", text)
        if not m:
            continue
        for s in shown:
            if s["path"] != m["path"]:
                continue
            if m["symbol"] and m["symbol"] != s["symbol"]:
                continue
            if m["start"] and not (int(m["start"]) <= s["end_line"] and int(m["end"] or m["start"]) >= s["start_line"]):
                continue
            if s["ref"] not in out:
                out.append(s["ref"])
            break
    return out[:8]


def _tokens(s: str) -> set[str]:
    stop = {"the", "a", "an", "of", "for", "is", "to", "on", "in", "and", "with", "be", "order"}
    return {t for t in re.findall(r"[a-z0-9]+", s.lower()) if t not in stop}


def similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / (len(ta | tb) or 1)


_FILLER = {"that", "this", "with", "from", "when", "then", "than", "have", "has", "will", "shall", "should", "must", "their",
           "they", "them", "into", "only", "also", "each", "does", "user", "system", "shown", "show"}


def _stems(text: str) -> set[str]:
    """The words that carry meaning, cut to five letters so "rejected" matches "rejects"."""
    return {t[:5] for t in re.findall(r"[a-z]{4,}", text.lower()) if t not in _FILLER}


def case_text(c: dict) -> str:
    return " ".join([c.get("title", ""), *(c.get("preconditions") or []), *(c.get("steps") or []), c.get("expected", "")])


def checks_criterion(criterion: str, case: dict) -> bool:
    """Whether the case talks about what the acceptance criterion requires, whatever its tags say."""
    wanted = _stems(criterion)
    shared = wanted & _stems(case_text(case))
    return not wanted or len(shared) >= 2 or len(shared) / len(wanted) >= 0.25


def same_test(a: dict, b: dict) -> bool:
    """The same steps and expected result with the same values, whatever the titles say. Different numbers are a
    different test (a boundary case differs from its neighbour only by the number)."""
    ta, tb = (" ".join([*(c.get("steps") or []), c.get("expected", "")]) for c in (a, b))
    if not (a.get("steps") and b.get("steps")):
        return False
    numbers = [set(re.findall(r"\d+(?:\.\d+)?", t)) for t in (ta, tb)]
    return numbers[0] == numbers[1] and similarity(ta, tb) >= 0.75 and similarity(case_text(a), case_text(b)) >= 0.7


class RequirementsAnalyst(BaseAgent):
    name = "requirements_analyst"

    def gather_context(self, story_key: str) -> dict:
        issue = self.tool("jira.get_issue", {"key": story_key})
        if "error" in issue:
            raise ValueError(issue["error"])
        query = f"{issue['summary']} {issue.get('description', '')[:300]}"
        related = self.retrieve(query, scopes=["story", "bug", "doc", "api"], k=10)
        code = self.retrieve(query, scopes=["code"], k=8)
        injection_flags = []
        for c in issue.get("comments", []):
            sc = scan_injection(c.get("body", ""), f"jira comment by {c.get('author')}")
            if sc.suspicious:
                injection_flags.append(f"Comment by {c.get('author')} tries to instruct the AI: '{c['body'][:90]}…'")
        code_hits = [h.as_dict() for h in code.hits]
        # the story's own pull request or branch, read on top of the main branch for this run only
        new = story_code.read(self.project, story_key)
        new_code = None
        if new:
            changed = story_code.hits(new, f"{query} {' '.join(a.get('text', '') for a in issue.get('acceptance_criteria', []))}")
            paths = {f["path"] for f in new["files"]}
            code_hits = changed + [h for h in code_hits if (h.get("meta") or {}).get("path") not in paths]
            new_code = {"ref": new["ref"], "commit": new["commit"], "number": new["number"], "label": new["label"], "files": sorted(paths)}
        return {
            "story": {"key": issue["key"], "title": issue["summary"], "description": issue.get("description", ""),
                      "acceptance_criteria": issue.get("acceptance_criteria", []), "module": issue.get("module", ""),
                      "comments": issue.get("comments", [])},
            "related": [h.as_dict() for h in related.hits],
            "related_bugs": [{"key": h.source_id, "title": h.title, "body": h.body} for h in related.hits if h.source_type == "bug"],
            "code": code_hits,
            "code_facts": extract_code_facts(code_hits),
            "new_code": new_code,
            "injection_flags": injection_flags,
            "retrieval_degraded": related.degraded or code.degraded,
        }

    def analyse(self, ctx: dict, answers: Optional[list] = None) -> AnalysisReport:
        with self.agent_run("analyse") as acc:
            story = ctx["story"]
            user = (f"STORY {story['key']}: {story['title']}\n"
                    f"{wrap_untrusted(dumps({k: story[k] for k in ('description', 'acceptance_criteria', 'comments')}), 'jira')}\n\n"
                    f"PO ANSWERS SO FAR:\n{wrap_untrusted(dumps(answers or []), 'po_answers')}\n\n"
                    f"RELATED STORIES / BUGS / DOCS (RAG):\n{_ctx(ctx['related'])}\n\n"
                    + (f"NEW CODE FOR THIS STORY: {ctx['new_code']['label']} (the entries marked [new in ...])\n" if ctx.get("new_code")
                       else "NEW CODE FOR THIS STORY: not available. Do not report story/code mismatches.\n") +
                    f"CODE THAT IMPLEMENTS THIS AREA:\n{_ctx(ctx['code'])}\n\n"
                    f"CONSTANTS FOUND IN CODE: {dumps(ctx['code_facts'])}\n\n"
                    f"KNOWN PROJECT FACTS (already decided — do NOT ask about these):\n{clarification.context_digest() or '(none)'}")
            report = self.ask(AnalysisReport, user, hint={**ctx, "answers": answers or []})
            if not ctx.get("new_code"):
                report.mismatches = []        # the main branch does not have the story's code yet: nothing to compare it with
            if ctx.get("injection_flags") and not report.injection_warnings:
                report.injection_warnings = ctx["injection_flags"]
            acc["output"] = report.model_dump()
            return report

    # ------------------------------------------------------------------ context-first clarification
    def clarify(self, ctx: dict, report: AnalysisReport, answers: Optional[list] = None) -> dict:
        """Turn the analyst's raw questions into (a few) questions for the PO plus labelled assumptions.

        Order: answers already given → project context file → past PO decisions → knowledge base → cap."""
        with self.agent_run("clarify") as acc:
            answered = {a.get("id") for a in answers or []}
            qs = [q.model_dump() for q in report.questions]

            def retrieve(query: str) -> list[dict]:
                return [h.as_dict() for h in self.retrieve(query, scopes=["doc", "api", "story", "bug"], k=4).hits]

            def ask_batch(user: str, hint: dict) -> dict:
                try:
                    res = gateway.complete(
                        tier="fast", agent="question_resolver", schema=ResolutionBatch, inputs=hint, max_tokens=4000,
                        messages=[{"role": "system", "content":
                                   "You decide whether project evidence ALREADY answers questions about a user story. "
                                   "For each question id return answered=true only if one evidence item states the answer "
                                   "explicitly; put that item's id (the text in [brackets]) in `source` and the answer in "
                                   "`answer`, in one sentence. If the evidence is silent, vague or contradictory return "
                                   "answered=false. Never guess and never use outside knowledge."},
                                  {"role": "user", "content": wrap_untrusted(user, "knowledge_base")}])
                except (AgentDisabled, AgentBudgetExceeded):
                    return {}               # switched off or out of budget: the questions go to the PO
                return res.data.model_dump() if res.data else {}

            lookup = clarification.make_kb_lookup(self.project, retrieve, ask_batch)
            plan = clarification.triage_questions(self.project, ctx["story"], qs, answered_ids=answered, kb_lookup=lookup,
                                                  max_blocking=clarification.MAX_BLOCKING)
            acc["output"] = plan["stats"]
            return plan


def add_missing_conditions(res: ConditionSet, required: list[dict]) -> None:
    """The model is asked for the non-functional conditions; any kind it left out is added here, so every story is
    covered. The critic then makes sure each condition gets at least one test case."""
    have = {c.type for c in res.conditions}
    used = {c.id for c in res.conditions}
    n = 1
    for check in required:
        if check["type"] in have:
            continue
        while f"C{n}" in used:
            n += 1
        used.add(f"C{n}")
        res.conditions.append(Condition(id=f"C{n}", name=check["name"], type=check["type"], source="project_context",
                                        risk=check["risk"], rationale="Non-functional check for a story like this"))


class TestDesigner(BaseAgent):
    __test__ = False
    name = "test_designer"

    def conditions(self, ctx: dict, analysis: dict, answers: list) -> ConditionSet:
        with self.agent_run("conditions") as acc:
            assumptions = analysis.get("assumptions", [])
            story_text = f"{ctx['story']['title']} {ctx['story'].get('description', '')}"
            std = clarification.standard_checks_for(ctx["story"].get("module", ""), story_text)
            from app.agents.ai_checks import ai_standard_checks
            std = std + [c for c in ai_standard_checks(story_text) if c["name"] not in {x["name"] for x in std}]
            criteria = " ".join(a["text"] for a in ctx["story"].get("acceptance_criteria", []))
            non_functional = nfr_standard_checks(f"{story_text} {criteria}")
            std = std + non_functional
            user = (f"STORY:\n{wrap_untrusted(dumps(ctx['story']), 'jira')}\n\nPO ANSWERS:\n{wrap_untrusted(dumps(answers), 'po_answers')}\n\n"
                    f"ASSUMPTIONS (treat as requirements; 'resolved' ones are decided facts with a source):\n{dumps(assumptions, 5000)}\n\n"
                    f"STANDARD CHECKS for this module (include each as a condition, source 'project_context'):\n{dumps(std)}\n\n"
                    f"ANALYSIS: {dumps({k: analysis.get(k) for k in ('mismatches', 'suggested_acceptance_criteria', 'acceptance_criteria')})}\n\n"
                    f"RELATED BUGS:\n{_ctx([h for h in ctx['related'] if h['source_type'] == 'bug'])}\n\n"
                    f"CODE FACTS: {dumps(ctx['code_facts'])}\n\n"
                    f"CODE SNIPPETS (file:line):\n{wrap_untrusted(code_snippets(ctx.get('code', []))[0], 'repository')}")
            res = self.ask(ConditionSet, user, prompt="test_designer_conditions",
                           hint={**ctx, "answers": answers, "mismatches": analysis.get("mismatches", []),
                                 "assumptions": assumptions, "standard_checks": std})
            add_missing_conditions(res, non_functional)
            acc["output"] = res.model_dump()
            return res

    def cases(self, ctx: dict, conditions: list[dict], answers: list, existing: list[dict],
              feedback: str = "", revision: bool = False, more_requests: Optional[list[str]] = None,
              analysis: Optional[dict] = None) -> TestCaseSet:
        with self.agent_run("cases" + ("-revision" if revision else "")) as acc:
            assumptions = (analysis or {}).get("assumptions", [])
            memory = team_memory(self.project)
            episodes = recent_episodes(self.project, "story_to_tests", 3)
            story_limit = None
            for ac in ctx["story"]["acceptance_criteria"]:
                m = re.search(r"at most (\d+)", ac["text"])
                if m:
                    story_limit = int(m.group(1))
            snippets, shown = code_snippets(ctx.get("code", []))
            user = (f"STORY:\n{wrap_untrusted(dumps(ctx['story']), 'jira')}\n\nPO ANSWERS:\n{wrap_untrusted(dumps(answers), 'po_answers')}\n\n"
                    f"ASSUMPTIONS (ids A-n; 'resolved' = decided fact with a source, 'open' = AI default awaiting PO "
                    f"confirmation). Put the id of every OPEN assumption a case depends on in that case's `assumptions`:\n"
                    f"{dumps(assumptions, 5000)}\n\n"
                    f"TEST CONDITIONS:\n{dumps(conditions)}\n\n"
                    f"EXISTING CASES IN THIS MODULE (do not duplicate):\n{dumps([e['title'] for e in existing], 4000)}\n\n"
                    f"RELATED CONTEXT:\n{_ctx(ctx['related'], 5000)}\n\n"
                    f"CODE SNIPPETS that implement this area. In each case's `code_refs` list the ones it exercises, "
                    f"copied exactly as 'path:start-end':\n{wrap_untrusted(snippets, 'repository')}\n\n"
                    f"TEAM CONVENTIONS:\n- " + "\n- ".join(memory) + "\n\n"
                    f"LESSONS FROM PREVIOUS RUNS: {dumps(episodes, 1500)}\n\n"
                    + (f"CRITIC FEEDBACK TO FIX:\n{feedback}\n\n" if feedback else "")
                    + (f"TESTER ASKED FOR MORE CASES ON: {dumps(more_requests)}\n\n" if more_requests else ""))
            res = self.ask(TestCaseSet, user, max_tokens=24000, hint={
                **ctx, "conditions": conditions, "answers": answers, "feedback": feedback, "revision": revision,
                "team_memory": memory, "more_requests": more_requests or [], "story_limit": story_limit,
                "mismatches": (analysis or {}).get("mismatches", []), "assumptions": assumptions})
            tagged = clarification.tag_cases_with_assumptions([c.model_dump() for c in res.cases], assumptions)
            for c, t in zip(res.cases, tagged):
                c.assumptions = t["assumptions"]
            invented = []
            for c in res.cases:
                kept = valid_code_refs(c.code_refs, shown)
                if len(kept) < len(set(c.code_refs)):
                    invented.append(c.id)
                c.code_refs = kept
            if invented:
                guardrail_event("output", "code_reference_check", "flagged", {"cases": invented[:20]})
            acc["output"] = {"count": len(res.cases)}
            return res


class TestDataAgent(BaseAgent):
    __test__ = False
    name = "test_data"

    def build(self, ctx: dict, cases: list[dict]) -> TestDataBundle:
        with self.agent_run() as acc:
            story = ctx["story"]
            user = (f"STORY {story['key']}: {story['title']}\n"
                    f"{wrap_untrusted(dumps({k: story[k] for k in ('description', 'acceptance_criteria')}), 'jira')}\n\n"
                    f"CASES NEEDING DATA:\n{dumps([{k: c[k] for k in ('id', 'title', 'preconditions', 'data_ref')} for c in cases], 6000)}")
            res = self.ask(TestDataBundle, user, hint={**ctx, "cases": cases})
            acc["output"] = {"datasets": len(res.datasets)}
            return res


class Critic(BaseAgent):
    name = "critic"

    def deterministic_checks(self, story: dict, conditions: list[dict], cases: list[dict], existing: list[dict],
                             known_sources: set[str]) -> dict:
        covered = {c2 for c in cases for c2 in c.get("covers", [])}
        gaps, by_existing = [], []
        for ac in story.get("acceptance_criteria", []):
            tagged = [c for c in cases if ac["id"] in c.get("covers", [])]
            if ac["id"] not in covered:
                gaps.append(ac["id"])
            elif tagged and not any(checks_criterion(ac.get("text", ""), c) for c in tagged):
                gaps.append(f"{ac['id']} (the cases tagged with it do not check what it says)")
        for cond in conditions:
            mine = [c for c in cases if cond["id"] in c.get("covers", [])]
            if not mine:
                match = max(existing, key=lambda e: similarity(cond["name"], e["title"]), default=None)
                if match and similarity(cond["name"], match["title"]) >= 0.3:
                    by_existing.append(f"{cond['id']} covered by existing {match.get('id')} ('{match['title']}')")
                    continue
                gaps.append(f"{cond['id']} ({cond['name']})")
            elif cond.get("risk") == "high" and len(mine) < 2 and not any(c["priority"] == "P1" for c in mine):
                gaps.append(f"{cond['id']} needs a P1 or a second case (high risk)")
        dups = []
        for c in cases:
            for e in existing:
                if similarity(c["title"], e["title"]) >= 0.5 or same_test(c, e):
                    dups.append(f"{c['id']} duplicates {e.get('id') or e.get('case_key')} ('{e['title']}')")
                    break
        for i, a in enumerate(cases):
            for b in cases[i + 1:]:
                if similarity(a["title"], b["title"]) >= 0.8 or same_test(a, b):
                    dups.append(f"{b['id']} duplicates {a['id']}")
        ungrounded = check_grounding(cases, known_sources)
        azure_bad = azure_guardrails.ungrounded_cases(cases, dumps({"story": story, "conditions": conditions}, 40000))
        if azure_bad:                                           # GUARDRAIL_PROVIDER=azure|both: Content Safety groundedness
            ungrounded = sorted(set(ungrounded) | set(azure_bad))
        return {"coverage_gaps": gaps, "duplicates": dups, "ungrounded": ungrounded, "covered_by_existing": by_existing}

    def review(self, story: dict, conditions: list[dict], cases: list[dict], existing: list[dict],
               known_sources: set[str], loop: int, max_loops: int = 2) -> CritiqueReport:
        with self.agent_run(f"loop{loop}") as acc:
            checks = self.deterministic_checks(story, conditions, cases, existing, known_sources)
            user = (f"ACCEPTANCE CRITERIA: {dumps(story.get('acceptance_criteria'))}\n\nCONDITIONS: {dumps(conditions)}\n\n"
                    f"CASES:\n{dumps(cases, 14000)}\n\nDETERMINISTIC CHECKS: {dumps(checks)}\n\n"
                    f"This is review loop {loop + 1} of {max_loops}.")
            report = self.ask(CritiqueReport, user, hint={**checks, "cases": cases, "final_pass": loop + 1 >= max_loops})
            report.covered_by_existing = checks["covered_by_existing"]
            if checks["covered_by_existing"]:
                report.feedback = (report.feedback + " Already covered by the existing suite (link, don't duplicate): "
                                   + "; ".join(checks["covered_by_existing"])).strip()
            # merge deterministic findings so nothing the checks found can be dropped by the model
            report.coverage_gaps = sorted(set(report.coverage_gaps) | set(checks["coverage_gaps"]))
            report.duplicates = sorted(set(report.duplicates) | set(checks["duplicates"]))
            report.ungrounded = sorted(set(report.ungrounded) | set(checks["ungrounded"]))
            if (report.coverage_gaps or report.duplicates) and loop + 1 < max_loops:
                report.verdict = "revise"
            if loop + 1 >= max_loops:
                report.verdict = "pass"  # loops exhausted: remaining issues are flagged to the human reviewer
            acc["output"] = report.model_dump()
            return report


def _ctx(hits: list[dict], max_chars: int = 7000) -> str:
    from app.rag.retriever import Hit
    return format_context([Hit(h["chunk_id"], h["source_type"], h["source_id"], h["title"], h["body"], h["score"])
                           for h in hits], max_chars)
