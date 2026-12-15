"""Application profiles: draft from a scan, edit, confirm once, version, detect drift, and feed agents."""
from __future__ import annotations

import ipaddress
import os
import socket
from copy import deepcopy
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import httpx
from sqlalchemy import select

from app.core.config import ROOT_DIR, insecure_tls
from app.core.observability import audit
from app.db.base import utcnow
from app.db.models import AppProfile
from app.db.session import session_scope
from app.onboarding import scanner

REQUIRED = [("name", "Application name"), ("repo.local_path", "The code (a repository or a folder)"),
            ("run.test", "Command that runs the tests"), ("run.base_url", "Base URL of the app under test"),
            ("modules", "At least one module")]


def allowed_roots() -> list[Path]:
    env = os.getenv("ONBOARDING_ROOTS", "")
    roots = [Path(p) for p in env.split(os.pathsep) if p] if env else [ROOT_DIR, ROOT_DIR.parent, Path.home()]
    from app.workspaces.repo import root as managed_repos
    return [r.expanduser().resolve() for r in [*roots, managed_repos()]]      # plus the copies QAForge clones itself


def check_path(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    if not any(p == r or r in p.parents for r in allowed_roots()):
        raise PermissionError("That folder is outside the allowed roots. Set ONBOARDING_ROOTS to add it.")
    if not p.is_dir():
        raise FileNotFoundError(f"folder not found: {p}")
    return p


def _get(d: dict, dotted: str):
    for k in dotted.split("."):
        d = (d or {}).get(k) if isinstance(d, dict) else None
    return d


def gaps(profile: dict) -> list[str]:
    out = []
    for key, label in REQUIRED:
        v = _get(profile, key)
        if key == "repo.local_path":
            v = v or _get(profile, "repo.url")
        elif key == "modules":
            v = [m for m in (v or []) if isinstance(m, dict) and (m.get("name") or "").strip()]
        if not v:
            out.append(label)
    return out


def _risk(name: str) -> str:
    n = name.lower()
    if any(k in n for k in ("pay", "refund", "checkout", "auth", "order", "billing", "security", "account")):
        return "high"
    return "medium" if any(k in n for k in ("admin", "api", "core", "service", "user", "report")) else "low"


def deterministic_profile(app_key: str, sc: dict, name: str = "", repo_url: str = "", base_url: str = "") -> dict:
    port = sc.get("port")
    return {
        "app_key": app_key, "name": name or app_key, "description": "",
        "repo": {"url": repo_url or sc["git"]["remote"], "local_path": sc["path"], "default_branch": sc["git"]["branch"]},
        "stack": {"languages": list(sc["languages"]), "frameworks": sc["frameworks"], "test_frameworks": sc["test_frameworks"]},
        "run": {**sc["commands"], "base_url": base_url or (f"http://localhost:{port}" if port else ""), "health_path": "/health"},
        "environments": [{"name": "local", "base_url": base_url or (f"http://localhost:{port}" if port else ""), "notes": ""}],
        "modules": [{"name": m["name"], "path": m["path"], "description": f"{m['files']} source files", "risk": _risk(m["name"])}
                    for m in sc["modules"]],
        "routes": [f"{r['method']} {r['path']}" for r in sc["routes"][:80]] + sc["pages"][:40],
        "test_assets": {"test_dirs": sc["test_dirs"], "ci_files": sc["ci_files"]},
        "auth": {"type": "unknown", "notes": ""}, "conventions": [], "risks": [], "open_questions": [],
    }


def _refine(profile: dict, sc: dict, app_key: str) -> dict:
    """The AI may only improve DESCRIPTIVE fields. Commands, paths and URLs always come from the scan or the human."""
    try:
        from app.onboarding.agent import AppOnboarder
        res = AppOnboarder(app_key).describe(profile, sc)
    except Exception as e:  # noqa: BLE001
        profile["open_questions"].append(f"AI description step was skipped ({type(e).__name__}); fill the descriptions by hand.")
        return profile
    if res.description:
        profile["description"] = res.description[:600]
    notes = {m.name: m for m in res.modules}
    for m in profile["modules"]:
        n = notes.get(m["name"])
        if n:
            m["description"] = (n.description or m["description"])[:300]
            m["risk"] = n.risk if n.risk in ("low", "medium", "high") else m["risk"]
    profile["conventions"] = [c[:200] for c in res.conventions[:8]]
    profile["risks"] = [c[:200] for c in res.risks[:8]]
    profile["open_questions"] = list(dict.fromkeys(profile["open_questions"] + [c[:200] for c in res.open_questions[:8]]))
    return profile


def draft(app_key: str, path: str, user: str, repo_url: str = "", name: str = "", base_url: str = "") -> dict:
    p = check_path(path)
    sc = scanner.scan(str(p))
    prof = deterministic_profile(app_key, sc, name, repo_url, base_url)
    prof = _refine(prof, sc, app_key)
    prof["open_questions"] = list(dict.fromkeys(prof["open_questions"] + [f"Please provide: {g}" for g in gaps(prof)]))
    with session_scope() as s:
        last = s.scalar(select(AppProfile.version).where(AppProfile.app_key == app_key).order_by(AppProfile.version.desc()).limit(1)) or 0
        for old in s.scalars(select(AppProfile).where(AppProfile.app_key == app_key, AppProfile.status == "draft")):
            old.status = "superseded"
        row = AppProfile(app_key=app_key, version=last + 1, status="draft", profile=prof, scan=sc, created_by=user)
        s.add(row)
        s.flush()
        out = to_dict(row)
    audit(user, "onboarding_draft_created", app_key, {"version": out["version"], "files": sc["files"]})
    return out


def _downloaded(path: str) -> bool:
    """True when the folder is the copy QAForge cloned itself, so the screen shows the repository, not the folder."""
    from app.workspaces.repo import root
    return bool(path) and root().resolve() in Path(path).resolve().parents


def to_dict(r: AppProfile) -> dict:
    return {"code_downloaded": _downloaded(_get(r.profile, "repo.local_path") or ""), "id": r.id, "app_key": r.app_key, "version": r.version, "status": r.status, "profile": r.profile,
            "gaps": gaps(r.profile), "created_by": r.created_by, "created_at": r.created_at.isoformat(),
            "confirmed_by": r.confirmed_by, "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None,
            "note": r.note, "scan_summary": {k: (r.scan or {}).get(k) for k in ("files", "languages", "facts_hash")}}


def get(profile_id: str) -> dict:
    with session_scope() as s:
        r = s.get(AppProfile, profile_id)
        if r is None:
            raise KeyError(profile_id)
        return to_dict(r)


def update_draft(profile_id: str, profile: dict, user: str) -> dict:
    with session_scope() as s:
        r = s.get(AppProfile, profile_id)
        if r is None:
            raise KeyError(profile_id)
        if r.status != "draft":
            raise ValueError("Only a draft can be edited. Use 'Revise' to start a new version.")
        merged = deepcopy(r.profile)
        for k, v in profile.items():
            if k != "app_key":
                merged[k] = v
        r.profile = merged
        return to_dict(r)


def confirm(profile_id: str, user: str, note: str = "") -> dict:
    with session_scope() as s:
        r = s.get(AppProfile, profile_id)
        if r is None:
            raise KeyError(profile_id)
        if r.status != "draft":
            raise ValueError(f"This profile is already {r.status}.")
        g = gaps(r.profile)
        if g:
            raise ValueError("Cannot confirm yet. Missing: " + "; ".join(g))
        for old in s.scalars(select(AppProfile).where(AppProfile.app_key == r.app_key, AppProfile.status == "confirmed")):
            old.status = "superseded"
        r.status, r.confirmed_by, r.confirmed_at, r.note = "confirmed", user, utcnow(), note[:500]
        out = to_dict(r)
    audit(user, "onboarding_confirmed", out["app_key"], {"version": out["version"]})
    return out


def revise(app_key: str, user: str) -> dict:
    with session_scope() as s:
        act = s.scalar(select(AppProfile).where(AppProfile.app_key == app_key, AppProfile.status == "confirmed")
                       .order_by(AppProfile.version.desc()).limit(1))
        if act is None:
            raise KeyError(app_key)
        last = s.scalar(select(AppProfile.version).where(AppProfile.app_key == app_key).order_by(AppProfile.version.desc()).limit(1)) or 0
        for old in s.scalars(select(AppProfile).where(AppProfile.app_key == app_key, AppProfile.status == "draft")):
            old.status = "superseded"
        row = AppProfile(app_key=app_key, version=last + 1, status="draft", profile=deepcopy(act.profile), scan=act.scan,
                         created_by=user, note=f"revision of v{act.version}")
        s.add(row)
        s.flush()
        return to_dict(row)


def active(app_key: str) -> Optional[dict]:
    with session_scope() as s:
        r = s.scalar(select(AppProfile).where(AppProfile.app_key == app_key, AppProfile.status == "confirmed")
                     .order_by(AppProfile.version.desc()).limit(1))
        return to_dict(r) if r else None


def versions(app_key: str) -> list[dict]:
    with session_scope() as s:
        rows = s.scalars(select(AppProfile).where(AppProfile.app_key == app_key).order_by(AppProfile.version.desc()))
        return [{k: v for k, v in to_dict(r).items() if k != "profile"} for r in rows]


def list_apps() -> list[dict]:
    with session_scope() as s:
        keys = sorted({r for r in s.scalars(select(AppProfile.app_key))})
    out = []
    for k in keys:
        vs = versions(k)
        act = next((v for v in vs if v["status"] == "confirmed"), None)
        dr = next((v for v in vs if v["status"] == "draft"), None)
        out.append({"app_key": k, "state": "confirmed" if act else "draft", "active_version": act["version"] if act else None,
                    "confirmed_by": act["confirmed_by"] if act else None, "confirmed_at": act["confirmed_at"] if act else None,
                    "draft_id": dr["id"] if dr else None, "draft_version": dr["version"] if dr else None,
                    "active_id": act["id"] if act else None})
    return out


def drift(app_key: str) -> dict:
    act = active(app_key)
    if act is None:
        raise KeyError(app_key)
    with session_scope() as s:
        row = s.get(AppProfile, act["id"])
        old = (row.scan or {}).get("facts") or {}
    path = act["profile"]["repo"]["local_path"]
    try:
        now = scanner.scan(str(check_path(path)))["facts"]
    except Exception as e:  # noqa: BLE001
        return {"app_key": app_key, "drifted": True, "changes": [f"cannot rescan {path}: {e}"], "checked_at": utcnow().isoformat()}
    changes: list[str] = []
    for key, label in [("languages", "languages"), ("frameworks", "frameworks"), ("tests", "test frameworks"),
                       ("modules", "modules"), ("routes", "routes"), ("pages", "pages"), ("ci", "CI files")]:
        a, b = set(old.get(key) or []), set(now.get(key) or [])
        if b - a:
            changes.append(f"new {label}: {', '.join(sorted(b - a)[:8])}")
        if a - b:
            changes.append(f"removed {label}: {', '.join(sorted(a - b)[:8])}")
    for k, v in (now.get("commands") or {}).items():
        if (old.get("commands") or {}).get(k, v) != v:
            changes.append(f"{k} command changed: '{old['commands'][k]}' -> '{v}'")
    if changes:
        audit("system", "onboarding_drift_detected", app_key, {"changes": len(changes)})
    return {"app_key": app_key, "drifted": bool(changes), "changes": changes, "checked_at": utcnow().isoformat()}


def verify(profile_id: str, check_url: bool = False) -> list[dict]:
    d = get(profile_id)
    p = d["profile"]
    checks = []
    path = _get(p, "repo.local_path")
    try:
        check_path(path or "")
        shown = _get(p, "repo.url") if _downloaded(path) else path
        checks.append({"check": "The code can be read", "ok": True, "detail": shown})
    except Exception as e:  # noqa: BLE001
        checks.append({"check": "The code can be read", "ok": False, "detail": str(e)})
    for k in ("install", "start", "test"):
        v = _get(p, f"run.{k}")
        checks.append({"check": f"{k} command is set", "ok": bool(v), "detail": v or "missing"})
    url = _get(p, "run.base_url")
    if check_url and url:
        u = urlparse(url)
        try:
            for info in socket.getaddrinfo(u.hostname, None):
                if ipaddress.ip_address(info[4][0]).is_link_local:
                    raise ValueError("link-local addresses are not allowed")
            r = httpx.get(url.rstrip("/") + (_get(p, "run.health_path") or ""), timeout=5,
                          follow_redirects=False, verify=not insecure_tls())
            checks.append({"check": "App answers at the base URL", "ok": r.status_code < 500, "detail": f"HTTP {r.status_code}"})
        except Exception as e:  # noqa: BLE001
            checks.append({"check": "App answers at the base URL", "ok": False, "detail": f"{type(e).__name__}: {str(e)[:120]} (is the app running?)"})
    return checks


def profile_block(project: str, limit: int = 1800) -> str:
    """A compact summary of the confirmed profile, appended to the prompts of agents that write tests or code."""
    try:
        act = active(project)
    except Exception:  # noqa: BLE001 (table missing in a very old database)
        return ""
    if not act:
        return ""
    p = act["profile"]
    lines = [f"APPLICATION PROFILE (confirmed by {act['confirmed_by']}, v{act['version']}): {p.get('name')} - {p.get('description', '')}",
             f"Stack: {', '.join(_get(p, 'stack.languages') or [])}; {', '.join(_get(p, 'stack.frameworks') or [])}; tests: {', '.join(_get(p, 'stack.test_frameworks') or [])}",
             f"Run tests with: {_get(p, 'run.test')}; base URL: {_get(p, 'run.base_url')}",
             "Modules: " + "; ".join(f"{m['name']} ({m['risk']} risk)" for m in p.get("modules", [])[:12])]
    if p.get("conventions"):
        lines.append("Conventions: " + "; ".join(p["conventions"][:6]))
    return "\n".join(lines)[:limit]
