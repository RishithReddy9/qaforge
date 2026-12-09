"""Connection settings saved from the UI. They live in <data dir>/connections.json (owner-only file permissions) and override
.env. Secrets are write-only: the API reports that one is set, never its value. Changes apply immediately: environment and
settings are updated and the MCP server processes are restarted on their next use."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from dotenv import dotenv_values

from app.core.config import ROOT_DIR, connections_file, settings
from app.core.observability import audit

SYSTEMS: dict[str, dict[str, str]] = {
    "jira": {"ATLASSIAN_MODE": "mode", "ATLASSIAN_SITE_URL": "text", "ATLASSIAN_EMAIL": "text", "ATLASSIAN_API_TOKEN": "secret",
             "JIRA_PROJECT_KEY": "text", "CONFLUENCE_SPACE_KEY": "text"},
    "testrail": {"TESTRAIL_MODE": "mode", "TESTRAIL_URL": "text", "TESTRAIL_USER": "text", "TESTRAIL_API_KEY": "secret",
                 "TESTRAIL_PROJECT": "text"},
    "github": {"CI_MODE": "mode", "GITHUB_REPO": "text", "GITHUB_ACTIONS_TOKEN": "secret", "GITHUB_WORKFLOW": "text",
               "GITHUB_BRANCH": "text"},
    "general": {"QAFORGE_DEFAULT_PROJECT": "text"},
}
MODES = {"ATLASSIAN_MODE": {"mock", "cloud"}, "TESTRAIL_MODE": {"mock", "real"}, "CI_MODE": {"mock", "github", "jenkins"}}
ALL_KEYS = {k: kind for system in SYSTEMS.values() for k, kind in system.items()}
DEFAULTS = {"ATLASSIAN_MODE": "mock", "TESTRAIL_MODE": "mock", "CI_MODE": "mock", "JIRA_PROJECT_KEY": "PAY",
            "CONFLUENCE_SPACE_KEY": "QA", "GITHUB_WORKFLOW": "ui-tests.yml", "GITHUB_BRANCH": "main", "QAFORGE_DEFAULT_PROJECT": "PAY"}


def _saved() -> dict[str, str]:
    f = connections_file()
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except Exception:  # noqa: BLE001
        return {}


def _write(d: dict[str, str]) -> None:
    f = connections_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d, indent=1), encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass


def _dotenv() -> dict[str, str]:
    p = ROOT_DIR / ".env"
    return {k: v for k, v in (dotenv_values(p) if p.exists() and not os.getenv("QAFORGE_SKIP_DOTENV") else {}).items() if v}


def effective(key: str) -> str:
    return os.environ.get(key, "") or DEFAULTS.get(key, "")


def status() -> dict[str, Any]:
    saved, env = _saved(), _dotenv()
    out: dict[str, Any] = {}
    for system, fields in SYSTEMS.items():
        rows = {}
        for k, kind in fields.items():
            src = "saved" if k in saved else ("env" if k in env else ("default" if k in DEFAULTS else "empty"))
            if kind == "secret":
                rows[k] = {"kind": kind, "set": bool(os.environ.get(k)), "source": src}
            else:
                rows[k] = {"kind": kind, "value": effective(k), "source": src}
        out[system] = rows
    return out


def _clean(key: str, value: Any) -> Optional[str]:
    """Normalise and validate one value. Returns None to leave the current value alone."""
    kind = ALL_KEYS[key]
    v = ("" if value is None else str(value)).strip()
    if kind == "secret" and v == "":
        return None                                    # blank secret field = keep what is saved
    if v == "__clear__":
        return ""
    if kind == "mode" and v not in MODES[key]:
        raise ValueError(f"{key} must be one of: {', '.join(sorted(MODES[key]))}")
    if key in ("ATLASSIAN_SITE_URL", "TESTRAIL_URL") and v:
        if not v.startswith(("https://", "http://")):
            raise ValueError(f"{key} must start with https://")
        v = v.rstrip("/")
    if key == "GITHUB_REPO" and v and not (v.count("/") == 1 and " " not in v):
        raise ValueError("GITHUB_REPO must look like owner/name")
    if key in ("JIRA_PROJECT_KEY", "QAFORGE_DEFAULT_PROJECT") and v:
        v = v.upper()
        if not v.replace("_", "").isalnum():
            raise ValueError(f"{key} may contain only letters, digits and underscores")
    return v[:500]


def save(values: dict[str, Any], user: str = "system") -> dict:
    saved = _saved()
    changed: list[str] = []
    for k, raw in (values or {}).items():
        if k not in ALL_KEYS:
            raise ValueError(f"unknown setting {k}")
        v = _clean(k, raw)
        if v is None:
            continue
        if saved.get(k) != v:
            saved[k] = v
            changed.append(k)
    _write(saved)
    apply_live()
    if changed:
        audit(user, "connections_saved", "connections", {"keys": changed})      # names only, never values
    return {"changed": changed}


def reset(keys: list[str], user: str = "system") -> dict:
    saved = _saved()
    env = _dotenv()
    for k in keys:
        if k in ALL_KEYS:
            saved.pop(k, None)
            if k in env:
                os.environ[k] = env[k]
            else:
                os.environ.pop(k, None)
    _write(saved)
    apply_live()
    audit(user, "connections_reset", "connections", {"keys": keys})
    return {"ok": True}


def apply_live() -> None:
    for k, v in _saved().items():
        os.environ[k] = v
    settings.atlassian_mode = effective("ATLASSIAN_MODE")
    settings.testrail_mode = effective("TESTRAIL_MODE")
    settings.ci_mode = effective("CI_MODE")
    settings.default_project = effective("QAFORGE_DEFAULT_PROJECT") or settings.default_project
    from app.mcp_client.gateway import mcp_gateway
    mcp_gateway.reset()
