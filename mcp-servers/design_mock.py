"""Mock design + API-spec MCP server (Figma frames and OpenAPI spec)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import load_state  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

app = MCPServer("design-mock")


@app.tool()
def figma_get_frames(file_key: str) -> dict:
    """Get frame descriptions for a Figma file."""
    return {"file": file_key, "frames": load_state("design")["figma"].get(file_key, [])}


@app.tool()
def openapi_get_spec() -> dict:
    """Get the OpenAPI spec of the Payments API."""
    return load_state("design")["openapi"]


if __name__ == "__main__":
    app.run()
