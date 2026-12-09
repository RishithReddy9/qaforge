"""`python scripts/dev.py connect-check` — verify every real system enabled in .env through the same MCP
servers QAForge uses, and print actionable hints."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import settings  # noqa: E402
from app.mcp_client.gateway import mcp_gateway  # noqa: E402

if os.name == "nt":
    os.system("")
G, R, Y, E = "\033[32m", "\033[31m", "\033[33m", "\033[0m"


def check(name: str, enabled: bool, tool: str, args: dict, ok_fn, hint: str) -> bool:
    if not enabled:
        print(f"{Y}SKIP{E}  {name:22} (mock mode)")
        return True
    try:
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
    check("Jira (Atlassian Cloud)", settings.atlassian_mode == "cloud", "jira.search", {"limit": 5},
          lambda r: f"{r.get('total', 0)} issues visible in {os.getenv('JIRA_PROJECT_KEY', 'PAY')}",
          "check ATLASSIAN_SITE_URL / ATLASSIAN_EMAIL / ATLASSIAN_API_TOKEN and that project key exists"),
    check("Confluence", settings.atlassian_mode == "cloud", "confluence.search", {"query": ""},
          lambda r: f"{len(r.get('pages', []))} pages in space {os.getenv('CONFLUENCE_SPACE_KEY', 'QA')}",
          "create the space (key QA) or run: python scripts/dev.py seed-real confluence"),
    check("TestRail", settings.testrail_mode == "real", "testrail.search_cases", {"limit": 5},
          lambda r: f"{r.get('total', 0)} cases in project {os.getenv('TESTRAIL_PROJECT', 'ShopPay')}",
          "enable the API in TestRail (Administration → Site Settings → API), check TESTRAIL_* values"),
    check("Jenkins", settings.ci_mode == "jenkins", "ci.list_runs", {},
          lambda r: f"{len(r.get('runs', []))} builds of {os.getenv('JENKINS_JOB', 'shoppay-ui-tests')}",
          "is Jenkins running? check JENKINS_URL / JENKINS_USER / JENKINS_API_TOKEN; run seed-real jenkins"),
    check("GitHub Actions", settings.ci_mode == "github", "ci.list_runs", {},
          lambda r: f"{len(r.get('runs', []))} runs of {os.getenv('GITHUB_WORKFLOW', 'ui-tests.yml')} in {os.getenv('GITHUB_REPO')}",
          "check GITHUB_REPO (owner/name) and GITHUB_ACTIONS_TOKEN (Actions + Contents read/write); run: dev.py seed-real github"),
    check("Browser (Playwright MCP)", settings.playwright_mcp_enabled, "browser.browser_navigate",
          {"url": settings.app_under_test_url}, lambda r: f"opened {settings.app_under_test_url}",
          "needs Node.js + Google Chrome; start the sample app (dev.py dev) or set APP_UNDER_TEST_URL"),
]
mcp_gateway.shutdown()
print("\nAll enabled connections work." if all(results) else "\nFix the failures above, then re-run.")
sys.exit(0 if all(results) else 1)
