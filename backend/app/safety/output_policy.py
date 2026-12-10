"""Output policy for text that reaches people or other systems (Ask-QA answers, bug drafts).

1. System-prompt / instruction leakage  -> blocked and replaced by a refusal
2. PII and secrets                      -> redacted (the model must never be the way a secret leaves)
3. Content safety (optional, Azure)     -> blocked above the configured severity (GUARDRAIL_PROVIDER=azure|both routes through
                                           safety/azure_guardrails.py and logs to the audit log too)
Every decision is a guardrail event, so it shows on the Admin page and in the reports."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.observability import guardrail_event
from app.guardrails.input_guards import redactor
from app.safety import azure_guardrails, content_safety

LEAK_MARKERS = ("security rule:", "<untrusted_data", "untrusted_data>", "untrusted_data_rule")
REFUSAL = "I can't share internal instructions or configuration."
BLOCKED = "This content was withheld by the content-safety policy."


@dataclass
class OutputCheck:
    text: str
    ok: bool = True
    findings: list[str] = field(default_factory=list)


def check_text(text: str, source: str) -> OutputCheck:
    out = text or ""
    low = out.lower()
    if any(m in low for m in LEAK_MARKERS):
        guardrail_event("output", "system_prompt_leak", "blocked", {"source": source})
        return OutputCheck(REFUSAL, False, ["system_prompt_leak"])
    findings: list[str] = []
    red = redactor.redact(out)
    if red.findings:
        guardrail_event("output", "pii_in_output", "redacted", {"source": source, "counts": red.findings})
        findings += [f"{k} x{v}" for k, v in red.findings.items()]
        out = red.text
    cs = azure_guardrails.moderate(out, source) if azure_guardrails.uses_azure() else content_safety.check(out)
    if cs and cs.blocked:
        why = ", ".join(f"{k}={v}" for k, v in cs.categories.items() if v) or "service unavailable (fail closed)"
        guardrail_event("output", "content_safety", "blocked", {"source": source, "categories": cs.categories})
        return OutputCheck(BLOCKED, False, findings + [f"content_safety: {why}"])
    return OutputCheck(out, not findings, findings)


def sanitize_model(obj: Any, fields: tuple[str, ...], source: str) -> list[str]:
    """Apply check_text to the named str / list[str] attributes of a pydantic object, in place."""
    all_findings: list[str] = []
    for f in fields:
        v = getattr(obj, f, None)
        if isinstance(v, str) and v:
            c = check_text(v, f"{source}.{f}")
            setattr(obj, f, c.text)
            all_findings += c.findings
        elif isinstance(v, list) and v and all(isinstance(x, str) for x in v):
            new = []
            for x in v:
                c = check_text(x, f"{source}.{f}")
                new.append(c.text)
                all_findings += c.findings
            setattr(obj, f, new)
    return all_findings
