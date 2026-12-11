"""Nothing is specific to the payments demo app: not the screens, not the search, not the facts the AI is told."""
import re
from pathlib import Path

from app.agents import clarification
from app.agents.design_agents import RequirementsAnalyst
from app.guardrails.input_guards import in_scope
from app.rag import retriever
from app.workspaces import context as wsx
from tests.support import workspace

ROOT = Path(__file__).resolve().parents[2]
PAYMENTS = re.compile(r"refund|chargeback|payment|\bupi\b|paise", re.IGNORECASE)


def test_the_screens_do_not_talk_about_refunds():
    found = [f.relative_to(ROOT).as_posix() for f in sorted((ROOT / "frontend" / "app").rglob("*.ts*"))
             if PAYMENTS.search(f.read_text(encoding="utf-8"))]
    assert found == []


def test_search_adds_no_payment_words():
    assert not PAYMENTS.search(str(retriever.SYNONYMS))


def test_a_payment_word_alone_does_not_make_a_question_in_scope():
    assert not in_scope("where is my refund")
    assert not in_scope("send me a payment")
    assert in_scope("What broke in the booking screen before?")


def test_the_code_search_uses_only_the_storys_words(monkeypatch):
    asked = []
    agent = RequirementsAnalyst("PAY")
    real = agent.retrieve

    def spy(query, scopes=None, **kw):
        asked.append((tuple(scopes or ()), query))
        return real(query, scopes=scopes, **kw)

    monkeypatch.setattr(agent, "retrieve", spy)
    story = agent.tool("jira.get_issue", {"key": "PAY-412"})
    agent.gather_context("PAY-412")
    code_query = next(q for scopes, q in asked if scopes == ("code",))
    assert code_query == f"{story['summary']} {story.get('description', '')[:300]}"


def test_each_workspace_has_only_its_own_project_facts(tmp_path):
    assert clarification.load_project_context()["facts"]                     # the sample repository has the file
    workspace.ensure("LIB", source_path=str(tmp_path))                       # another product, no file
    with wsx.use("LIB"):
        assert clarification.load_project_context() == {}
        assert clarification.context_digest() == "" and clarification.scope_terms() == []
    (tmp_path / "project_context.yaml").write_text("facts:\n- id: F-LOAN-1\n  keywords: [[loan, days]]\n"
                                                   "  statement: A loan lasts 21 days.\n", encoding="utf-8")
    with wsx.use("LIB"):
        assert "21 days" in clarification.context_digest() and "CVV" not in clarification.context_digest()
