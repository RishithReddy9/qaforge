"""Context-first clarification.

The Requirements Analyst raises every question it can think of. Before any of them reaches the Product Owner
they go through this pipeline:

  1. already answered?      → answers given earlier in this run
  2. past PO decisions      → answers remembered from earlier stories (never ask the same thing twice)
  3. knowledge base (LLM)   → Jira stories / bugs, Confluence, code, API spec; answer must cite an evidence id
  4. cap                    → at most MAX_BLOCKING questions go to the PO, the rest become labelled assumptions

Everything that is not asked becomes an ASSUMPTION with a source, so test cases built on it can be tagged and
the PO can confirm or correct them later in one batch."""
from __future__ import annotations

import re
from typing import Callable, Optional

from sqlalchemy import select

from app.core.config import settings
from app.core.observability import audit
from app.db.models import Assumption, TeamMemory
from app.db.session import session_scope

MAX_BLOCKING = max(0, settings.max_blocking_questions)
DECISION_SIM = 0.6          # token overlap needed to treat a past decision as the answer to a new question
_STOP = {"the", "a", "an", "of", "for", "is", "to", "on", "in", "and", "with", "be", "or", "are", "do", "does", "should",
         "what", "how", "when", "where", "which", "if", "it", "that", "this", "can", "there", "any", "by", "as", "at",
         "from", "they", "their", "have", "has", "we", "will", "would", "must", "expected"}


# ------------------------------------------------------------------------------------------- tokens
def _norm(t: str) -> str:
    t = t.lower()
    return t[:-1] if len(t) > 4 and t.endswith("s") and not t.endswith("ss") else t


def tokens(text: str) -> set[str]:
    return {_norm(t) for t in re.findall(r"[a-z0-9]+", (text or "").lower())}


def _content_tokens(text: str) -> set[str]:
    return {t for t in tokens(text) if t not in _STOP}


def _overlap(a: str, b: str) -> float:
    ta, tb = _content_tokens(a), _content_tokens(b)
    return len(ta & tb) / (len(ta | tb) or 1)


# ------------------------------------------------------------------------------------- scope terms
_SCOPE_STOP = _STOP | {"only", "every", "all", "not", "into", "user", "users", "page", "new", "able", "want", "so", "my", "our"}


def scope_terms(project: str) -> list[str]:
    """Words that make a question 'about this project' for Ask-QA's scope check, taken from the workspace's own synced Jira
    stories (titles and modules), so a question about a product term is not refused just because 'test' is not in it."""
    from app.db.models import Requirement
    words: set[str] = set()
    with session_scope() as s:
        for title, module in s.execute(select(Requirement.title, Requirement.module).where(Requirement.project == project)):
            for text in (title or "", (module or "").replace(".", " ").replace("_", " ")):
                words |= {w for w in re.findall(r"[a-z][a-z0-9-]{2,}", text.lower()) if w not in _SCOPE_STOP}
    return sorted(words)


# ---------------------------------------------------------------------------------- decision memory
def decisions(project: str) -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(TeamMemory).where(TeamMemory.project == project, TeamMemory.kind == "decision",
                                                  TeamMemory.active.is_(True))
                         .order_by(TeamMemory.created_at.desc())).all()
        out = []
        for r in rows:
            q, _, a = r.content.partition(" || ")
            out.append({"id": r.id, "question": q.strip(), "answer": a.strip(), "source": r.source})
        return out


def remember_decision(project: str, question: str, answer: str, source: str) -> None:
    """Store a PO answer so the same question is never asked again (on any story)."""
    if not question.strip() or not answer.strip() or answer.startswith("UNANSWERED"):
        return
    with session_scope() as s:
        for m in s.scalars(select(TeamMemory).where(TeamMemory.project == project, TeamMemory.kind == "decision")):
            if m.content.partition(" || ")[0].strip().lower() == question.strip().lower():
                m.content, m.source, m.active = f"{question.strip()} || {answer.strip()}", source, True
                return
        s.add(TeamMemory(project=project, kind="decision", content=f"{question.strip()} || {answer.strip()}",
                         source=source, weight=2.0))
    audit("clarification", "decision_remembered", source, {"question": question[:200]})


def match_decision(question: str, past: list[dict]) -> Optional[dict]:
    best, best_s = None, 0.0
    for d in past:
        sc = _overlap(question, d["question"])
        if sc > best_s:
            best, best_s = d, sc
    return best if best and best_s >= DECISION_SIM else None


# ------------------------------------------------------------------------------------------- pipeline
def triage_questions(project: str, story: dict, questions: list[dict], *, answered_ids: Optional[set] = None,
                     kb_lookup: Optional[Callable[[list[dict]], dict]] = None, max_blocking: int = MAX_BLOCKING) -> dict:
    """Return {'questions': [...to ask...], 'assumptions': [...], 'stats': {...}}.

    kb_lookup(unresolved_questions) -> {question_id: {"answer", "source"}} (grounded answers only)."""
    past = decisions(project)
    answered_ids = answered_ids or set()
    assumptions: list[dict] = []
    # "from_context" stays (always 0) so reports and stored runs from before the context file was removed keep their shape
    stats = {"raised": len(questions), "from_answers": 0, "from_context": 0, "from_decisions": 0,
             "from_knowledge_base": 0, "demoted": 0, "asked": 0}

    def add(q: dict, statement: str, source: str, kind: str, status: str) -> None:
        # R-n = decided fact found in the project (a requirement); A-n = an assumption someone should confirm
        prefix = "R" if status == "resolved" else "A"
        n = sum(1 for a in assumptions if a["id"].startswith(prefix + "-")) + 1
        assumptions.append({"id": f"{prefix}-{n}", "question": q["question"], "statement": statement.strip(),
                            "source": source, "kind": kind, "status": status, "related_ac": q.get("related_ac"),
                            "why": q.get("why", "")})

    remaining: list[dict] = []
    for q in questions:
        if q["id"] in answered_ids:
            stats["from_answers"] += 1
            continue
        d = match_decision(q["question"], past)
        if d:
            add(q, d["answer"], f"decision:{d['id']}", "decision", "resolved")
            stats["from_decisions"] += 1
            continue
        remaining.append(q)

    if remaining and kb_lookup:
        try:
            found = kb_lookup(remaining) or {}
        except Exception as e:  # lookup is best-effort: on failure fall through to asking/assuming
            audit("clarification", "kb_lookup_failed", story.get("key", ""), {"error": str(e)[:200]})
            found = {}
        still = []
        for q in remaining:
            hit = found.get(q["id"])
            if hit and hit.get("answer") and hit.get("source"):
                add(q, hit["answer"], f"kb:{hit['source']}", "knowledge_base", "resolved")
                stats["from_knowledge_base"] += 1
            else:
                still.append(q)
        remaining = still

    blocking = [q for q in remaining if q.get("blocking", True)]
    # when there are too many, keep the ones tied to an acceptance criterion first, then the ones raised first
    ranked = sorted(enumerate(blocking), key=lambda t: (t[1].get("related_ac") is None, t[0]))
    ask_ids = {q["id"] for _, q in ranked[:max_blocking]}
    asked = [q for q in remaining if q["id"] in ask_ids]
    for q in remaining:
        if q["id"] in ask_ids:
            continue
        default = q.get("assumed_answer") or "Not specified. Tests assume the conventional behaviour and are flagged for PO confirmation."
        add(q, default, "ai_default", "assumed", "open")
        stats["demoted"] += 1
    stats["asked"] = len(asked)
    return {"questions": asked, "assumptions": assumptions, "stats": stats}


# --------------------------------------------------------------------------------- knowledge-base lookup
def make_kb_lookup(project: str, retrieve: Callable[[str], list[dict]], ask_batch: Callable[[str, dict], dict]):
    """Build the callable used by triage_questions. `retrieve(query)` returns hit dicts; `ask_batch` calls the LLM."""

    def lookup(qs: list[dict]) -> dict:
        evidence: dict[str, str] = {}
        for q in qs:
            for h in retrieve(q["question"])[:3]:
                evidence.setdefault(h["source_id"], f"{h['title']}: {h['body'][:600]}")
        for d in decisions(project)[:30]:
            evidence[d["id"]] = f"PO decision — {d['question']} → {d['answer']}"
        if not evidence:
            return {}
        res = ask_batch(
            "\n".join(f"{q['id']}: {q['question']}" for q in qs) + "\n\nEVIDENCE:\n"
            + "\n".join(f"[{k}] {v}" for k, v in evidence.items()),
            {"questions": qs, "evidence": evidence})
        out = {}
        for r in res.get("resolutions", []):
            # grounding rule: the cited evidence id must exist, otherwise the answer is discarded
            if r.get("answered") and r.get("answer") and r.get("source") in evidence:
                out[r["question_id"]] = {"answer": r["answer"], "source": r["source"]}
        return out

    return lookup


# --------------------------------------------------------------------------------------- persistence
def save_assumptions(project: str, story_key: str, run_id: str, assumptions: list[dict]) -> None:
    """Replace the story's still-open/resolved assumptions with this run's set (confirmed/corrected ones stay as
    decisions in memory and are found again by the pipeline)."""
    with session_scope() as s:
        for old in s.scalars(select(Assumption).where(Assumption.project == project, Assumption.story_key == story_key)):
            s.delete(old)
        for a in assumptions:
            s.add(Assumption(project=project, story_key=story_key, run_id=run_id, key=a["id"], question=a["question"],
                             statement=a["statement"], source=a["source"], kind=a["kind"], status=a["status"],
                             related_ac=a.get("related_ac")))


def tag_cases_with_assumptions(cases: list[dict], assumptions: list[dict]) -> list[dict]:
    """Deterministic backstop: tag every case with the assumptions it relies on (ids like 'A-3').

    A case relies on an assumption when the model said so, or when it shares at least 3 distinctive words with the
    assumption's statement or question. Tags are 'A-n: statement' strings so reviewers see them directly."""
    by_id = {a["id"]: a for a in assumptions}
    for c in cases:
        blob_t = _content_tokens(" ".join([c.get("title", ""), c.get("expected", ""), *c.get("steps", []),
                                           *c.get("preconditions", [])]))
        tagged: dict[str, str] = {}
        for raw in c.get("assumptions", []) or []:
            m = re.match(r"\s*(A-\d+)\b", raw)
            if m and m.group(1) in by_id:
                tagged[m.group(1)] = f"{m.group(1)}: {by_id[m.group(1)]['statement']}"
            else:
                tagged[raw] = raw  # a free-text assumption from the model is kept as is
        for a in assumptions:
            if a["status"] == "resolved":
                continue  # source-backed facts are requirements, not assumptions
            shared = blob_t & _content_tokens(a["statement"] + " " + a["question"])
            if len(shared) >= 3:
                tagged.setdefault(a["id"], f"{a['id']}: {a['statement']}")
        c["assumptions"] = list(tagged.values())
    return cases


# ------------------------------------------------------------------------------- confirm / correct later
def review_assumption(asm_id: str, statement: Optional[str] = None, user: str = "po") -> dict:
    """PO confirms an assumption as is, or corrects it. Either way the answer is remembered as a decision.

    A correction flags every test case that was tagged with the assumption (review note) so the tester can re-check
    or regenerate those cases; nothing already published is changed silently."""
    from app.db.models import TestCase
    with session_scope() as s:
        a = s.get(Assumption, asm_id)
        if a is None:
            raise KeyError(asm_id)
        corrected = bool(statement and statement.strip() and statement.strip() != a.statement.strip())
        if corrected:
            a.statement = statement.strip()
        a.status, a.source = ("corrected", "po_correction") if corrected else ("confirmed", "po_confirmation")
        a.kind = "decision"
        project, question, final, key, run_id, story_key = a.project, a.question, a.statement, a.key, a.run_id, a.story_key
        affected: list[str] = []
        if corrected:
            for tc in s.scalars(select(TestCase).where(TestCase.run_id == run_id)):
                if any(str(x).startswith(f"{key}:") or x == key for x in (tc.assumptions or [])):
                    note = f"Assumption {key} was corrected by the PO — re-check this case"
                    tc.review_note = f"{tc.review_note}; {note}".strip("; ") if tc.review_note else note
                    affected.append(tc.case_key)
    remember_decision(project, question, final, f"po:{story_key}")
    audit(user, "assumption_corrected" if corrected else "assumption_confirmed", f"{story_key}:{key}",
          {"statement": final[:300], "affected_cases": affected})
    return {"ok": True, "status": "corrected" if corrected else "confirmed", "affected_cases": affected}
