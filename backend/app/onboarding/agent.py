"""App Onboarder agent: writes the descriptive parts of a profile from scan facts (never from file contents)."""
from __future__ import annotations

from app.agents.base import BaseAgent, dumps
from app.agents.schemas import AppProfileDraft


class AppOnboarder(BaseAgent):
    name = "app_onboarder"

    def describe(self, profile: dict, scan: dict) -> AppProfileDraft:
        with self.agent_run("describe") as acc:
            facts = {"name": profile["name"], "languages": scan["languages"], "frameworks": scan["frameworks"],
                     "test_frameworks": scan["test_frameworks"], "modules": scan["modules"], "routes": [f"{r['method']} {r['path']}" for r in scan["routes"][:60]],
                     "pages": scan["pages"][:30], "test_dirs": scan["test_dirs"], "ci_files": scan["ci_files"], "commands": scan["commands"]}
            res = self.ask(AppProfileDraft, f"SCAN FACTS (file names and declarations only):\n{dumps(facts, 9000)}",
                           hint={"facts": facts, "name": profile["name"]}, max_tokens=4000)
            acc["output"] = res.model_dump()
            return res
