"""Redact secrets and personal data from anything about to be stored or exported: tool inputs and results, error texts,
CI logs. Pattern redaction only (no call to Azure for every log line)."""
from __future__ import annotations

from typing import Any


def clean(value: Any) -> Any:
    """The same shape with every string redacted."""
    from app.guardrails.input_guards import redactor
    if isinstance(value, str):
        return redactor.redact(value, azure=False).text
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    return value
