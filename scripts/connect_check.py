"""`python scripts/dev.py connect-check` — verify every real system enabled in .env through the same MCP
servers QAForge uses, and print actionable hints."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.connections.store import github_connected, jira_connected  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.db.session import init_db  # noqa: E402
from app.mcp_client.gateway import mcp_gateway  # noqa: E402
from app.workspaces import context, service as workspaces  # noqa: E402

if os.name == "nt":
    os.system("")
G, R, Y, E = "\033[32m", "\033[31m", "\033[33m", "\033[0m"
init_db()
WORKSPACE = sys.argv[1] if len(sys.argv) > 1 else next(iter(workspaces.all_keys()), "")
APP_URL = context.mapping(WORKSPACE)["app_url"] if WORKSPACE else ""


def check(name: str, enabled: bool, tool: str, args: dict, ok_fn, hint: str) -> bool:
    if not enabled:
        print(f"{Y}SKIP{E}  {name:22} (not configured)")
        return True
    if not WORKSPACE and not tool.startswith("browser."):
        print(f"{Y}SKIP{E}  {name:22} (no workspace yet: create one on the Setup page)")
        return True
    try:
        with context.use(WORKSPACE):
            res = mcp_gateway.call("connect_check", tool, args, timeout=120)
        if isinstance(res, dict) and res.get("error"):
            raise RuntimeError(res["error"])
        print(f"{G}PASS{E}  {name:22} {ok_fn(res)}")
        return True
    except Exception as e:  # noqa: BLE001
        if "ERR_CONNECTION_REFUSED" in str(e):
            hint = "the sample app is not running — start `python scripts/dev.py dev` in another terminal, then run this check again"
        print(f"{R}FAIL{E}  {name:22} {str(e)[:600]}\n      hint: {hint}")
        return False


def azure_check() -> bool:
    """One tiny chat call to the first configured Azure deployment (same provider class the gateway uses)."""
    if not (settings.azure_endpoint and settings.azure_api_key):
        print(f"{Y}SKIP{E}  {'Azure AI Foundry':22} (AZURE_FOUNDRY_ENDPOINT / AZURE_FOUNDRY_API_KEY not set)")
        return True
    names = ["AZURE_DEPLOYMENT", "AZURE_DEPLOYMENT_FAST", "AZURE_DEPLOYMENT_REASONING", "AZURE_DEPLOYMENT_JUDGE"]
    dep = next((os.getenv(n) for n in names if os.getenv(n)), "")
    if not dep:
        print(f"{R}FAIL{E}  {'Azure AI Foundry':22} no deployment name set\n      hint: set AZURE_DEPLOYMENT=<deployment name from the Foundry portal>")
        return False
    from app.llm.gateway import model_caps
    from app.llm.providers import get_provider
    caps = model_caps(f"azure/{dep}")
    try:
        r = get_provider("azure").chat(dep, [{"role": "user", "content": "Reply with exactly: pong"}], json_mode=False,
                                       temperature=None, max_tokens=200, reasoning_style=not caps["temperature"])
        print(f"{G}PASS{E}  {'Azure AI Foundry':22} deployment '{dep}' answered ({r.tokens_in}+{r.tokens_out} tokens)")
        return True
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        hint = "check AZURE_FOUNDRY_ENDPOINT and AZURE_FOUNDRY_API_KEY"
        if "404" in msg or "DeploymentNotFound" in msg:
            hint = f"no deployment named '{dep}': use the DEPLOYMENT name (not the model name) from Foundry → Models + endpoints"
        elif "401" in msg or "403" in msg:
            hint = "the key is wrong or lacks access to this resource; copy it again from Foundry → Keys and Endpoint"
        elif "max_tokens" in msg or "max_completion_tokens" in msg or "temperature" in msg:
            hint = f"add to models.yaml: models: azure/{dep}: {{temperature: false}} (reasoning-style model)"
        elif "SSL" in msg or "certificate" in msg.lower():
            hint = "corporate TLS inspection: set AZURE_FOUNDRY_CA_BUNDLE to your company CA file (or HTTPS_PROXY)"
        print(f"{R}FAIL{E}  {'Azure AI Foundry':22} {type(e).__name__}: {msg[:500]}\n      hint: {hint}")
        return False


results = [
    azure_check(),
    check("Jira (Atlassian Cloud)", jira_connected(), "jira.search", {"limit": 5},
          lambda r: f"{r.get('total', 0)} issues visible in {WORKSPACE}",
          "check ATLASSIAN_SITE_URL / ATLASSIAN_EMAIL / ATLASSIAN_API_TOKEN and that project key exists"),
    check("Confluence", jira_connected(), "confluence.search", {"query": ""},
          lambda r: f"{len(r.get('pages', []))} pages in the Confluence space of {WORKSPACE}",
          "pick a Confluence space on the workspace (Setup, step 2)"),
    check("GitHub Actions", github_connected(), "ci.list_runs", {},
          lambda r: f"{len(r.get('runs', []))} runs for {WORKSPACE}",
          "check the repository on the workspace and the GitHub token (Actions + Contents read/write)"),
    check("Browser (Playwright MCP)", settings.playwright_mcp_enabled and bool(APP_URL), "browser.browser_navigate",
          {"url": APP_URL}, lambda r: f"opened {APP_URL}",
          "needs Node.js + Google Chrome, and an application URL on the workspace"),
]
mcp_gateway.shutdown()
print("\nAll enabled connections work." if all(results) else "\nFix the failures above, then re-run.")
sys.exit(0 if all(results) else 1)
