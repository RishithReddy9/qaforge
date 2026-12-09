"""Agent specs are declarative YAML (PDF section 5 'Agent contract'), version-controlled like code."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

import yaml

SPEC_DIR = Path(__file__).with_name("specs")
PROMPT_DIR = Path(__file__).with_name("prompts")


@dataclass
class AgentSpec:
    agent: str
    version: str
    description: str
    model_tier: str
    input_schema: str
    output_schema: str
    rag_scopes: list[str] = field(default_factory=list)
    mcp_tools: list[str] = field(default_factory=list)
    limits: dict = field(default_factory=dict)
    guardrails: list[str] = field(default_factory=list)
    evals: list[str] = field(default_factory=list)
    autonomy: str = "L1"


@lru_cache(maxsize=None)
def get_spec(name: str) -> Optional[AgentSpec]:
    p = SPEC_DIR / f"{name}.yaml"
    if not p.exists():
        return None
    return AgentSpec(**yaml.safe_load(p.read_text(encoding="utf-8")))


def list_specs() -> list[AgentSpec]:
    return [s for p in sorted(SPEC_DIR.glob("*.yaml")) if (s := get_spec(p.stem))]


@lru_cache(maxsize=None)
def load_prompt(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")
