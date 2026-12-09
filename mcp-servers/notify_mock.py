"""Mock Slack / Teams MCP server: messages are appended to data/mock_state/notifications.json."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import STATE_DIR  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("notify-mock")
FILE = STATE_DIR / "notifications.json"
ALLOWED_CHANNELS = {"#qa-payments", "#devops", "#release"}


@app.tool()
def slack_post_message(channel: str, text: str) -> dict:
    """Post a message to an allowed channel."""
    if channel not in ALLOWED_CHANNELS:
        return {"error": f"Channel {channel} is not in the allowed list {sorted(ALLOWED_CHANNELS)}"}
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    items = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else []
    items.append({"channel": channel, "text": text, "at": datetime.now().isoformat(timespec="seconds")})
    FILE.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"ok": True, "count": len(items)}


@app.tool()
def slack_list_messages(channel: str = "") -> dict:
    """List posted messages."""
    items = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else []
    return {"messages": [m for m in items if not channel or m["channel"] == channel]}


if __name__ == "__main__":
    app.run()
