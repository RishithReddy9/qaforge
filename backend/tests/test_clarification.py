"""Context-first clarification: fewer questions to the PO, everything else a labelled, sourced assumption."""
from sqlalchemy import select

from app.agents import clarification as cl
from app.db.models import Approval, Assumption, TeamMemory, TestCase
from app.db.session import session_scope
from tests.support import fake_llm as mock_llm
from app.workflows import engine, story_to_tests  # noqa: F401
from tests.test_workflows import _approve_comment  # noqa: E402


def _pay460_questions():
    story = {"key": "PAY-460", "description": "Returning customers can pay with a saved card after CVV re-entry.",
             "acceptance_criteria": [{"id": "AC-1", "text": "Saved cards show brand and last 4 digits only."}]}
    return story, mock_llm._analysis({"story": story})["questions"]


def _pending(run_id):
    with session_scope() as s:
        return [(a.id, a.gate, a.payload) for a in s.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status == "pending"))]


def test_twelve_questions_become_few():
    story, qs = _pay460_questions()
    assert len(qs) == 12
    plan = cl.triage_questions("PAY", story, qs)
    st = plan["stats"]
    assert st["raised"] == 12 and st["from_context"] == 0
    assert len(plan["questions"]) <= cl.MAX_BLOCKING
    # every question is either asked or has an assumption with a source
    assert len(plan["questions"]) + len(plan["assumptions"]) == 12
    assert all(a["source"] and a["statement"] for a in plan["assumptions"])


def test_no_hand_written_context_file_answers_questions():
    """Answers come only from this workspace's decisions and its Jira, Confluence and code, never from a global file."""
    q = {"id": "Q1", "question": "Is CVV re-entry mandatory for every saved card payment?", "why": "", "blocking": True}
    plan = cl.triage_questions("OTHER", {"key": "OTHER-1"}, [q])
    assert plan["questions"] and not any(a["source"].startswith("project_context") for a in plan["assumptions"])
    assert not hasattr(cl, "load_project_context")


def test_scope_terms_come_from_the_workspace_own_stories():
    from app.db.models import Requirement
    with session_scope() as s:
        s.add(Requirement(project="SCOPEA", external_id="SCOPEA-1", title="Warehouse pallet relabelling", module="logistics.pallets"))
        s.add(Requirement(project="SCOPEB", external_id="SCOPEB-1", title="Telescope mirror calibration", module="optics"))
    a, b = cl.scope_terms("SCOPEA"), cl.scope_terms("SCOPEB")
    assert {"warehouse", "pallet", "relabelling", "logistics"} <= set(a) and "telescope" not in a
    assert "telescope" in b and "pallet" not in b


def test_cap_keeps_at_most_three_blocking_and_demotes_the_rest():
    qs = [{"id": f"Q{i}", "question": f"Unrelated business rule number {i} about widget{i}?", "why": "", "blocking": True,
           "related_ac": "AC-1" if i % 2 else None, "assumed_answer": f"default {i}"} for i in range(1, 9)]
    plan = cl.triage_questions("PAY", {"key": "X"}, qs)
    assert len(plan["questions"]) == 3
    assert all(q["related_ac"] == "AC-1" for q in plan["questions"]), "AC-linked questions are asked first"
    demoted = [a for a in plan["assumptions"] if a["kind"] == "assumed"]
    assert len(demoted) == 5 and all(a["status"] == "open" and a["source"] == "ai_default" for a in demoted)
    assert demoted[0]["statement"].startswith("default")


def test_non_blocking_questions_are_never_asked():
    qs = [{"id": "Q1", "question": "What colour is the footer widget?", "why": "", "blocking": False, "assumed_answer": "Brand blue"}]
    plan = cl.triage_questions("PAY", {"key": "X"}, qs)
    assert plan["questions"] == [] and plan["assumptions"][0]["statement"] == "Brand blue"


def test_decisions_are_remembered_across_stories():
    q = {"id": "Q1", "question": "How long is the loyalty points expiry grace period for gold members?", "why": "", "blocking": True}
    assert cl.triage_questions("PAY", {"key": "X"}, [q])["questions"], "unknown the first time"
    cl.remember_decision("PAY", q["question"], "30 days", "po:TEST-1")
    again = {**q, "id": "Q9", "question": "What is the loyalty points expiry grace period for gold members?"}
    plan = cl.triage_questions("PAY", {"key": "Y"}, [again])
    assert plan["questions"] == [] and plan["assumptions"][0]["statement"] == "30 days"
    assert plan["assumptions"][0]["source"].startswith("decision:")
    # decisions are not style conventions for the test designer
    from app.memory.service import team_memory
    assert not any("30 days" in m for m in team_memory("PAY"))


def test_unanswered_questions_are_not_remembered():
    cl.remember_decision("PAY", "Some question that was never answered about zebra?", "UNANSWERED — proceed", "po:T")
    with session_scope() as s:
        assert not [m for m in s.scalars(select(TeamMemory).where(TeamMemory.kind == "decision")) if "zebra" in m.content]


def test_kb_answers_must_cite_real_evidence():
    q = {"id": "Q1", "question": "What is the nightly batch cutoff for settlement files?", "why": "", "blocking": True}

    def retrieve(_):
        return [{"source_id": "DOC-1", "title": "Settlement", "body": "Files are cut off at 23:30 IST."}]

    good = cl.make_kb_lookup("PAY", retrieve, lambda u, h: {"resolutions": [
        {"question_id": "Q1", "answered": True, "answer": "23:30 IST", "source": "DOC-1"}]})
    bad = cl.make_kb_lookup("PAY", retrieve, lambda u, h: {"resolutions": [
        {"question_id": "Q1", "answered": True, "answer": "midnight", "source": "DOC-999"}]})
    p1 = cl.triage_questions("PAY", {"key": "X"}, [q], kb_lookup=good)
    assert p1["questions"] == [] and p1["assumptions"][0]["source"] == "kb:DOC-1"
    p2 = cl.triage_questions("PAY", {"key": "X"}, [q], kb_lookup=bad)
    assert len(p2["questions"]) == 1, "an answer citing evidence that does not exist is discarded"


def test_kb_lookup_failure_falls_back_to_asking():
    def boom(_):
        raise RuntimeError("llm down")
    q = {"id": "Q1", "question": "What is the quantum flux limit for tenants?", "why": "", "blocking": True}
    plan = cl.triage_questions("PAY", {"key": "X"}, [q], kb_lookup=boom)
    assert len(plan["questions"]) == 1


def test_pay460_workflow_asks_few_and_tags_cases():
    rid = engine.start("story_to_tests", "PAY", "PAY-460", {"story_key": "PAY-460"}, wait=True)
    _approve_comment(rid)                       # the Jira comment with the questions is approved first
    (apr, gate, payload), = _pending(rid)
    assert gate == "clarify"
    assert 1 <= len(payload["questions"]) <= cl.MAX_BLOCKING, payload["question_stats"]
    assert payload["question_stats"]["raised"] == 12
    assert len(payload["assumptions"]) >= 9
    ans = [{"id": q["id"], "answer": "A returning customer has completed at least one paid order"} for q in payload["questions"]]
    # PO also corrects one open assumption straight at the gate
    open_ids = [a["id"] for a in payload["assumptions"] if a["status"] == "open"]
    if open_ids:
        ans.append({"id": open_ids[0], "answer": "Checkout state is NOT preserved on retry"})
    engine.resume(rid, apr, {"status": "answered", "answers": ans}, wait=True)
    (apr, gate, payload), = _pending(rid)
    assert gate == "review"
    with session_scope() as s:
        rows = s.scalars(select(Assumption).where(Assumption.story_key == "PAY-460")).all()
        assert rows and all(r.source for r in rows)
        if open_ids:
            assert any(r.status == "corrected" for r in rows)
        cases = s.scalars(select(TestCase).where(TestCase.run_id == rid)).all()
        assert cases
    engine.resume(rid, apr, {"status": "approved"}, wait=True)


def test_review_assumption_confirm_and_correct():
    with session_scope() as s:
        s.add(Assumption(id="asm_t1", project="PAY", story_key="PAY-999", run_id="run_t1", key="A-1", question="Is X inclusive?",
                         statement="X is inclusive", source="ai_default", kind="assumed", status="open"))
        s.add(Assumption(id="asm_t2", project="PAY", story_key="PAY-999", run_id="run_t1", key="A-2", question="Is Y capped?",
                         statement="Y is capped at 5", source="ai_default", kind="assumed", status="open"))
        s.add(TestCase(project="PAY", run_id="run_t1", case_key="TC-T-01", module="m", title="t", preconditions=[], steps=[],
                       expected="e", priority="P2", technique="boundary", covers=[], sources=[], confidence=0.8,
                       assumptions=["A-2: Y is capped at 5"]))
        s.add(TestCase(project="PAY", run_id="run_t1", case_key="TC-T-02", module="m", title="t2", preconditions=[], steps=[],
                       expected="e", priority="P2", technique="boundary", covers=[], sources=[], confidence=0.8,
                       assumptions=["A-1: X is inclusive"]))
    ok = cl.review_assumption("asm_t1")
    assert ok["status"] == "confirmed" and ok["affected_cases"] == []
    fixed = cl.review_assumption("asm_t2", "Y is capped at 10")
    assert fixed["status"] == "corrected" and fixed["affected_cases"] == ["TC-T-01"]
    with session_scope() as s:
        tc = s.scalar(select(TestCase).where(TestCase.case_key == "TC-T-01"))
        assert "A-2" in tc.review_note
        assert not s.scalar(select(TestCase).where(TestCase.case_key == "TC-T-02")).review_note
    assert any(d["answer"] == "Y is capped at 10" for d in cl.decisions("PAY"))


def test_tagging_backstop_links_cases_to_open_assumptions_only():
    asm = [{"id": "A-1", "question": "Ordering of saved cards?", "statement": "Saved cards are ordered by most recently used first",
            "status": "open", "source": "ai_default", "kind": "assumed"},
           {"id": "A-2", "question": "CVV mandatory?", "statement": "CVV re-entry is mandatory on every saved card payment",
            "status": "resolved", "source": "project_context:F-CVV-1", "kind": "context"}]
    cases = [{"title": "Saved cards are listed most recently used first", "expected": "Cards ordered by last used", "steps": ["Open checkout"],
              "preconditions": ["Customer has three saved cards"], "assumptions": []},
             {"title": "CVV is required for saved card payment", "expected": "CVV mandatory", "steps": [], "preconditions": [], "assumptions": []}]
    out = cl.tag_cases_with_assumptions(cases, asm)
    assert out[0]["assumptions"] and out[0]["assumptions"][0].startswith("A-1:")
    assert out[1]["assumptions"] == [], "resolved, source-backed facts are requirements, not assumptions"


def test_second_run_on_same_story_asks_nothing():
    """Once the PO answered Q-1 and Q-5 they are remembered, so the next run goes straight to review."""
    first = engine.start("story_to_tests", "PAY", "PAY-460", {"story_key": "PAY-460"}, wait=True)
    _approve_comment(first)
    pend = _pending(first)
    if pend and pend[0][1] == "clarify":      # first run in a fresh database
        apr, _, payload = pend[0]
        engine.resume(first, apr, {"status": "answered", "answers": [{"id": q["id"], "answer": "decided by PO"} for q in payload["questions"]]}, wait=True)
        pend = _pending(first)
        engine.resume(first, pend[0][0], {"status": "approved"}, wait=True)
    second = engine.start("story_to_tests", "PAY", "PAY-460", {"story_key": "PAY-460"}, wait=True)
    _approve_comment(second)                    # open assumptions are still listed in a comment for the PO
    (apr, gate, payload), = _pending(second)
    assert gate == "review", "no clarify gate: every question is answered by context or remembered decisions"
    with session_scope() as s:
        srcs = {a.source.split(":")[0] for a in s.scalars(select(Assumption).where(Assumption.story_key == "PAY-460"))}
        assert "decision" in srcs
    engine.resume(second, apr, {"status": "approved"}, wait=True)
