"""Writes to outside systems that must be reported truthfully: a refused action is never shown as done."""
from __future__ import annotations

from typing import Any, Optional

from app.core.redaction import clean
from app.mcp_client.gateway import ApprovalRequired, ToolError, ToolNotAllowed, mcp_gateway


class ActionFailed(Exception):
    pass


def attempt(actor: str, tool: str, args: dict, approval_id: Optional[str] = None) -> tuple[dict[str, Any], str]:
    """Run the tool. Returns (result, '') when the other system confirmed it, otherwise (result, why not)."""
    try:
        res = mcp_gateway.call(actor, tool, args, approval_id=approval_id)
    except (ToolError, ToolNotAllowed, ApprovalRequired) as e:
        return {}, clean(str(e))[:300]
    if isinstance(res, dict) and res.get("ok") and not res.get("error"):
        return res, ""
    return {}, clean(str((res.get("error") if isinstance(res, dict) else "") or "the other system did not confirm it"))[:300]
