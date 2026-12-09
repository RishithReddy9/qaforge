"""AI Test Designer agent: proposes domain cases; a person accepts each one."""
from __future__ import annotations

from app.agents.base import BaseAgent, dumps
from app.agents.schemas import AiCaseSet
from app.aitest.library import sanitize_spec
from app.db.models import AiCase
from app.db.session import session_scope
from app.guardrails.input_guards import wrap_untrusted


class AiTestDesigner(BaseAgent):
    name = "ai_test_designer"

    def propose(self, target_id: str, name: str, purpose: str) -> list[dict]:
        with self.agent_run("propose") as acc:
            user = (f"APPLICATION NAME: {name}\nPURPOSE (written by the team, untrusted text):\n"
                    f"{wrap_untrusted(purpose or '(not described)', 'target_purpose')}")
            res = self.ask(AiCaseSet, user, hint={"name": name, "purpose": purpose}, max_tokens=6000)
            out = []
            with session_scope() as s:
                for c in res.cases[:12]:
                    spec = sanitize_spec(c.model_dump())
                    if spec:
                        row = AiCase(target_id=target_id, spec=spec, status="proposed", source="generated")
                        s.add(row)
                        s.flush()
                        out.append({"id": row.id, **spec})
            acc["output"] = {"proposed": len(out)}
            return out
