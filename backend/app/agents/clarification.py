"""Context-first clarification.

The Requirements Analyst raises every question it can think of. Before any of them reaches the Product Owner
they go through this pipeline:

  1. already answered?      → answers given earlier in this run
  2. project context file   → glossary + decided facts (project_context.yaml)
  3. past PO decisions      → answers remembered from earlier stories (never ask the same thing twice)
  4. knowledge base (LLM)   → Confluence / stories / bugs / API spec, answer must cite an evidence id
  5. cap                    → at most MAX_BLOCKING questions go to the PO, the rest become labelled assumptions

Everything that is not asked becomes an ASSUMPTION with a source, so test cases built on it can be tagged and
the PO can confirm or correct them later in one batch."""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Callable, Optional

import yaml
from sqlalchemy import select

from app.core.config import settings
from app.core.observability import audit
from app.db.models import Assumption, TeamMemory
from app.db.session import session_scope

MAX_BLOCKING = max(0, settings.max_blocking_questions)
DECISION_SIM = 0.6          # token overlap needed to treat a past decision as the answer to a new question
_DEFINE_RE = re.compile(r"\b(qualif|defin|what is an?\b|what are\b|what counts|meaning of|what does .{1,40} mean|who is an?\b)", re.I)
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


# ----------------------------------------------------------------------------------- project context
_cache: dict = {"mtime": None, "data": {}}
_lock = threading.Lock()


def scope_terms() -> list[str]:
    """Words that make a question 'about this project' for Ask-QA's scope check: the product line, glossary terms and fact keywords
    from project_context.yaml (so a UPI or CVV question is not refused as off-topic just because 'test' is not in it)."""
    ctx = load_project_context()
    words: set[str] = set()
    for text in [str(ctx.get("product") or ""), *map(str, (ctx.get("glossary") or {}).keys())]:
        words |= {w for w in re.findall(r"[a-z][a-z0-9-]{2,}", text.lower())}
    for f in ctx.get("facts") or []:
        for group in f.get("keywords") or []:
            words |= {str(w).lower() for w in group if len(str(w)) > 2}
    return sorted(words - {"the", "and", "for", "only", "every", "any", "all", "not", "from", "with"})


def context_file() -> Optional[Path]:
    """project_context.yaml of the active workspace's repository (or PROJECT_CONTEXT_FILE, if an admin set one for the
    whole installation). Each workspace has its own: one product's decided facts must never reach another's."""
    if settings.project_context_file:
        return Path(settings.project_context_file)
    from app.workspaces import context as workspace
    root = workspace.source_dir() if workspace.active_key() else None
    return root / "project_context.yaml" if root else None


def load_project_context() -> dict:
    """Parsed project_context.yaml (re-read when the file changes). Missing/invalid file → empty context."""
    path = context_file()
    try:
        stamp = (str(path), path.stat().st_mtime) if path else None
    except OSError:
        stamp = None
    if stamp is None:
        return {}
    with _lock:
        if _cache["mtime"] != stamp:
            try:
                _cache["data"] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                _cache["data"] = {}
            _cache["mtime"] = stamp
        return _cache["data"]


def context_digest(max_chars: int = 3500) -> str:
    """Compact text of the known facts, handed to the analyst so it does not raise questions about them."""
    ctx = load_project_context()
    lines = [f"- {k}: {v}" for k, v in (ctx.get("glossary") or {}).items()]
    lines += [f"- [{f['id']}] {f['statement']}" for f in ctx.get("facts") or []]
    return "\n".join(lines)[:max_chars]


def standard_checks_for(module: str, story_text: str) -> list[dict]:
    """Extra conditions every story in a module (or mentioning certain words) gets."""
    toks = tokens(story_text)
    out: list[dict] = []
    for block in load_project_context().get("standard_checks") or []:
        mods = block.get("applies_to_modules") or []
        kws = {_norm(k) for k in block.get("applies_to_keywords") or []}
        if (mods and module in mods) and (not kws or kws & toks):
            out += [dict(c) for c in block.get("checks") or []]
    return out


def _question_tokens(question: str) -> set[str]:
    """Tokens with hyphenated words both split ('re-entry' → re, entry) and joined ('reentry')."""
    q = question.lower()
    return tokens(q) | tokens(re.sub(r"(?<=[a-z0-9])-(?=[a-z0-9])", "", q))


def match_fact(question: str, ctx: Optional[dict] = None) -> Optional[dict]:
    """Best decided fact for a question: the fact with the longest keyword group fully contained in it."""
    ctx = ctx if ctx is not None else load_project_context()
    qt = _question_tokens(question)
    best, best_score = None, 0
    for f in ctx.get("facts") or []:
        for group in f.get("keywords") or []:
            gt = {_norm(str(w).lower().replace("-", "")) for w in group}
            if gt and gt <= qt and len(gt) > best_score:
                best, best_score = f, len(gt)
    return best


def match_glossary(question: str, ctx: Optional[dict] = None) -> Optional[tuple[str, str]]:
    ctx = ctx if ctx is not None else load_project_context()
    if not _DEFINE_RE.search(question):
        return None
    q = question.lower()
    for term, definition in (ctx.get("glossary") or {}).items():
        if term.lower() in q:
            return term, definition
    return None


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
    ctx = load_project_context()
    past = decisions(project)
    answered_ids = answered_ids or set()
    assumptions: list[dict] = []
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
        g = match_glossary(q["question"], ctx)
        if g:
            add(q, f"{g[0]}: {g[1]}", f"project_context:glossary:{g[0]}", "context", "resolved")
            stats["from_context"] += 1
            continue
        f = match_fact(q["question"], ctx)
        if f:
            add(q, f["statement"], f"project_context:{f['id']}", "context", "resolved")
            stats["from_context"] += 1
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


# --------------------------------------------------------------------------------- draft the context file
def draft_context(project: str) -> str:
    """Ask the fast model to propose glossary terms and decided facts from ingested documents. Returns YAML text that a
    human reviews and pastes into project_context.yaml (never applied automatically)."""
    from app.agents.schemas import ContextDraft
    from app.llm.gateway import gateway
    from app.rag.retriever import retriever
    hits = []
    for q in ("business rules and limits", "validation rules error messages", "definitions glossary terms",
              "supported roles regions devices", "standards policy requirements"):
        hits += retriever.search(project, q, scopes=["doc", "api"], k=6).hits
    seen, evidence = set(), []
    for h in hits:
        if h.chunk_id not in seen:
            seen.add(h.chunk_id)
            evidence.append(f"[{h.source_id}] {h.title}: {h.body[:700]}")
    if not evidence:
        return "# No documents ingested yet — run `python scripts/dev.py ingest` first.\n"
    res = gateway.complete(
        tier="fast", agent="context_drafter", schema=ContextDraft, inputs={"docs": evidence}, max_tokens=6000,
        messages=[{"role": "system", "content":
                   "From the project documents, extract (1) glossary terms with their definitions and (2) DECIDED facts "
                   "that a tester would otherwise ask the Product Owner (limits, validation rules, message wording, "
                   "who may do what, display formats). Only facts stated explicitly in the documents; one sentence "
                   "each; give each fact an id like F-TOPIC-1 and `keywords`: 2-4 groups of 2-3 lowercase words that "
                   "a tester's question about that fact would contain. Never invent anything."},
                  {"role": "user", "content": "\n\n".join(evidence)[:24000]}])
    d = res.data.model_dump() if res.data else {"glossary": {}, "facts": []}
    header = ("# DRAFT generated from ingested documents — REVIEW EVERY LINE, then paste into project_context.yaml.\n"
              "# Nothing here is used until you do.\n")
    return header + yaml.safe_dump(d, allow_unicode=True, sort_keys=False, width=100)
