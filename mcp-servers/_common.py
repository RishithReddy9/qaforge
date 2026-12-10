"""Shared helpers for the mock MCP servers: JSON state that persists under data/mock_state/."""
from __future__ import annotations

import contextvars
import functools
import inspect
import json
import os
import shutil
import threading
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = ROOT / "seed"
STATE_DIR = Path(os.getenv("QAFORGE_DATA_DIR", ROOT / "data")) / "mock_state"
_lock = threading.Lock()


def state_path(name: str) -> Path:
    return STATE_DIR / f"{name}.json"


def load_state(name: str) -> dict:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    p = state_path(name)
    if not p.exists():
        shutil.copy(SEED_DIR / f"{name}.json", p)
    with _lock:
        return json.loads(p.read_text(encoding="utf-8"))


def save_state(name: str, data: dict) -> None:
    with _lock:
        tmp = state_path(name).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(state_path(name))


def contains(hay: str, needle: str) -> bool:
    words = [w for w in needle.lower().split() if len(w) > 2]
    h = hay.lower()
    return all(w in h for w in words) if words else True


# ------------------------------------------------------------------------------------------------ workspaces
_ws: contextvars.ContextVar = contextvars.ContextVar("qaforge_ws", default=None)


def workspace_tools(app) -> None:
    """Every @app.tool() gets an extra `ws_context` argument: the workspace mapping the QAForge gateway sends with EACH
    call (callers cannot set it: the gateway overwrites it). Tools read it through `ws()` / `ws_value()`."""
    orig = app.tool

    def tool(*a, **kw):
        register = orig(*a, **kw)

        def apply(fn):
            @functools.wraps(fn)
            def wrapped(*args, ws_context: Optional[dict] = None, **kws):
                token = _ws.set(ws_context) if ws_context is not None else None
                try:
                    return fn(*args, **kws)
                finally:
                    if token is not None:
                        _ws.reset(token)

            sig = inspect.signature(fn, eval_str=True)
            extra = inspect.Parameter("ws_context", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=Optional[dict])
            wrapped.__signature__ = sig.replace(parameters=[*sig.parameters.values(), extra])
            wrapped.__annotations__ = {**{p.name: p.annotation for p in sig.parameters.values()}, "return": sig.return_annotation,
                                       "ws_context": Optional[dict]}
            return register(wrapped)
        return apply

    app.tool = tool


def ws() -> Optional[dict]:
    """The mapping of the current call, or None when a tool function is called directly (scripts, tests)."""
    return _ws.get()


def ws_is_default() -> bool:
    c = _ws.get()
    return c is None or bool(c.get("is_default"))


def ws_value(field: str, env: str, default: str = "") -> str:
    """The workspace's value. Only the default workspace falls back to .env: any other workspace with a blank field gets
    '' so it can never reach another workspace's project or repository."""
    c = _ws.get()
    if c is not None and c.get(field):
        return str(c[field])
    return os.getenv(env, default) if ws_is_default() else ""
