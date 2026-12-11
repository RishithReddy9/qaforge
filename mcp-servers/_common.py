"""Shared helpers for QAForge's MCP servers: where they keep files, and which workspace a call is for."""
from __future__ import annotations

import contextvars
import functools
import inspect
import os
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = Path(os.getenv("QAFORGE_DATA_DIR", ROOT / "data")) / "tool_state"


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
