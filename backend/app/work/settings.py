"""Per-workspace settings that people change on the web."""
from __future__ import annotations

from app.db.models import WorkspaceSetting
from app.db.session import session_scope


def get(project: str) -> dict:
    with session_scope() as s:
        row = s.get(WorkspaceSetting, project)
        data = dict(row.data or {}) if row else {}
    return {"keep_data_internal": bool(data.get("keep_data_internal", False)),
            "critical_modules": list(data.get("critical_modules", [])),
            "online_eval_percent": int(data.get("online_eval_percent", 0))}


def save(project: str, keep_data_internal: bool, critical_modules: list[str], online_eval_percent: int | None = None) -> dict:
    data = {"keep_data_internal": bool(keep_data_internal),
            "critical_modules": [m.strip() for m in critical_modules if m.strip()][:50]}
    with session_scope() as s:
        previous = s.get(WorkspaceSetting, project)
        if online_eval_percent is None:
            online_eval_percent = int((previous.data or {}).get("online_eval_percent", 0)) if previous else 0
        data["online_eval_percent"] = online_eval_percent
        s.merge(WorkspaceSetting(workspace_key=project, data=data))
    return data


def critical_modules(project: str) -> list[str]:
    return get(project)["critical_modules"]


def keep_data_internal(project: str) -> bool:
    return get(project)["keep_data_internal"]
