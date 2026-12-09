"""Load the QAForge demo scenario (story 'Partial refunds', 15 bugs, docs, 40 test cases, a CI job) into your
REAL free/trial accounts: Atlassian Cloud (Jira + Confluence), TestRail and CI (GitHub Actions in the cloud, or a local Jenkins).

Usage:  python scripts/dev.py seed-real            (all systems whose mode is real in .env)
        python scripts/dev.py seed-real jira       (only one: jira | confluence | testrail | github | jenkins)
        python scripts/dev.py push-sample          (upload changed sample-app files to your GitHub repo)

Idempotent: items that already exist (same summary/title) are skipped. Seeded Jira issues carry the label
'qaforge-seed'. The mapping demo-key -> real-key is written to data/real_seed_map.json.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mcp-servers"))
sys.path.insert(0, str(ROOT / "seed"))

from dotenv import load_dotenv  # noqa: E402

if not os.environ.get("QAFORGE_SKIP_DOTENV"):
    load_dotenv(ROOT / ".env")

from _http import Api, ApiError, text_to_storage  # noqa: E402
import build_seed as S  # noqa: E402

DATA = Path(os.getenv("QAFORGE_DATA_DIR", ROOT / "data"))
MAP_FILE = DATA / "real_seed_map.json"
OK, WARN, ERR = "  ✓", "  !", "  ✗"


def load_map() -> dict:
    return json.loads(MAP_FILE.read_text(encoding="utf-8")) if MAP_FILE.exists() else {}


def save_map(m: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    MAP_FILE.write_text(json.dumps(m, indent=2), encoding="utf-8")


# ------------------------------------------------------------------------------------- Jira
def seed_jira() -> None:
    print("\n[Jira]")
    site, key = os.getenv("ATLASSIAN_SITE_URL", ""), os.getenv("JIRA_PROJECT_KEY", "PAY")
    api = Api(site, os.getenv("ATLASSIAN_EMAIL", ""), os.getenv("ATLASSIAN_API_TOKEN", ""))
    me = api.get("/rest/api/2/myself")
    print(f"{OK} authenticated as {me.get('displayName')} ({site})")
    try:
        api.get(f"/rest/api/2/project/{key}")
        print(f"{OK} project {key} exists")
    except ApiError:
        print(f"{WARN} project {key} not found — trying to create it…")
        try:
            api.post("/rest/api/2/project", json={
                "key": key, "name": "ShopPay Payments", "projectTypeKey": "software",
                "projectTemplateKey": "com.pyxis.greenhopper.jira:gh-simplified-scrum-classic",
                "leadAccountId": me["accountId"], "assigneeType": "PROJECT_LEAD"})
            print(f"{OK} created project {key}")
        except ApiError as e:
            sys.exit(f"{ERR} Could not create project automatically ({e}).\n"
                     f"     Create it in Jira: Projects → Create project → Scrum → key '{key}', then re-run.")
    types = [t["name"] for t in api.get(f"/rest/api/2/issue/createmeta/{key}/issuetypes").get("issueTypes", [])
             or api.get(f"/rest/api/2/issue/createmeta/{key}/issuetypes").get("values", [])]
    story_t = "Story" if "Story" in types else "Task"
    bug_t = "Bug" if "Bug" in types else "Task"
    print(f"{OK} issue types: stories → {story_t}, bugs → {bug_t}")

    existing = {}
    token = None
    while True:
        body = {"jql": f'project = "{key}" AND labels = "qaforge-seed"', "fields": ["summary"], "maxResults": 100}
        if token:
            body["nextPageToken"] = token
        res = api.post("/rest/api/2/search/jql", json=body)
        existing.update({i["fields"]["summary"]: i["key"] for i in res.get("issues", [])})
        token = res.get("nextPageToken")
        if not token:
            break
    m = load_map()

    def create(fields: dict) -> str:
        for _ in range(3):
            try:
                return api.post("/rest/api/2/issue", json={"fields": fields})["key"]
            except ApiError as e:
                if "priority" in str(e) and "priority" in fields:
                    fields.pop("priority")
                    continue
                raise
        raise ApiError("create failed")

    for b in S.BUGS:
        bkey, title, module, sev, status, body = b
        if title in existing:
            m[bkey] = existing[title]
            continue
        labels = [module, "qaforge-seed"] + (["bug"] if bug_t == "Task" else [])
        real = create({"project": {"key": key}, "summary": title, "description": body, "issuetype": {"name": bug_t},
                       "labels": labels, "priority": {"name": {"P1": "Highest", "P2": "High", "P3": "Medium"}.get(sev, "Medium")}})
        m[bkey] = real
        if status == "Closed":
            ts = api.get(f"/rest/api/2/issue/{real}/transitions").get("transitions", [])
            done = next((t for t in ts if t["to"].get("statusCategory", {}).get("key") == "done" or t["to"]["name"].lower() == "done"), None)
            if done:
                api.post(f"/rest/api/2/issue/{real}/transitions", json={"transition": {"id": done["id"]}})
        print(f"{OK} bug {bkey} → {real}  {title}")

    for st in S.STORIES:
        if st["summary"] in existing:
            m[st["key"]] = existing[st["summary"]]
            continue
        desc = st["description"] + "\n\nh3. Acceptance criteria\n" + "\n".join(
            f"* {a['id']}: {a['text']}" for a in st["acceptance_criteria"])
        if st.get("links", {}).get("figma"):
            desc += f"\n\nFigma: {st['links']['figma']}"
        labels = [st["module"], "qaforge-seed"] + (["ready-for-qa"] if st["status"] == "Ready for QA" else [])
        real = create({"project": {"key": key}, "summary": st["summary"], "description": desc,
                       "issuetype": {"name": story_t}, "labels": labels})
        m[st["key"]] = real
        for c in st.get("comments", []):
            api.post(f"/rest/api/2/issue/{real}/comment", json={"body": f"[{c['author']}] {c['body']}"})
        if st["status"] == "Done":
            ts = api.get(f"/rest/api/2/issue/{real}/transitions").get("transitions", [])
            done = next((t for t in ts if t["to"].get("statusCategory", {}).get("key") == "done"), None)
            if done:
                api.post(f"/rest/api/2/issue/{real}/transitions", json={"transition": {"id": done["id"]}})
        print(f"{OK} story {st['key']} → {real}  {st['summary']}")
    save_map(m)
    print(f"{OK} Jira ready: {site}/jira/software/projects/{key}/issues   (map saved to {MAP_FILE.name})")


# ------------------------------------------------------------------------------- Confluence
def seed_confluence() -> None:
    print("\n[Confluence]")
    site, space = os.getenv("ATLASSIAN_SITE_URL", ""), os.getenv("CONFLUENCE_SPACE_KEY", "QA")
    api = Api(site, os.getenv("ATLASSIAN_EMAIL", ""), os.getenv("ATLASSIAN_API_TOKEN", ""))
    res = api.get("/wiki/api/v2/spaces", params={"keys": space}).get("results", [])
    if not res:
        print(f"{WARN} space {space} not found — trying to create it…")
        for path, body in (("/wiki/api/v2/spaces", {"key": space, "name": "QA Knowledge"}),
                           ("/wiki/rest/api/space", {"key": space, "name": "QA Knowledge"})):
            try:
                api.post(path, json=body)
                break
            except ApiError:
                continue
        res = api.get("/wiki/api/v2/spaces", params={"keys": space}).get("results", [])
        if not res:
            sys.exit(f"{ERR} Create a Confluence space with key '{space}' (Spaces → Create space), then re-run.")
    sid = res[0]["id"]
    titles = {p["title"] for p in api.get(f"/wiki/api/v2/spaces/{sid}/pages", params={"limit": 100}).get("results", [])}
    m = load_map()
    for page in S.CONFLUENCE:
        if page["title"] in titles:
            print(f"{OK} page exists: {page['title']}")
            continue
        body = re.sub(r"\b(BUG-\d+|PAY-\d+)\b", lambda x: m.get(x.group(1), x.group(1)), page["body"])
        api.post("/wiki/api/v2/pages", json={"spaceId": sid, "status": "current", "title": page["title"],
                                              "body": {"representation": "storage", "value": text_to_storage(body)}})
        print(f"{OK} page created: {page['title']}")
    print(f"{OK} Confluence ready: {site}/wiki/spaces/{space}")


# --------------------------------------------------------------------------------- TestRail
def seed_testrail() -> None:
    print("\n[TestRail]")
    base, name = os.getenv("TESTRAIL_URL", ""), os.getenv("TESTRAIL_PROJECT", "ShopPay")
    api = Api(base, os.getenv("TESTRAIL_USER", ""), os.getenv("TESTRAIL_API_KEY", ""))

    def call(method, ep, body=None):
        return api.request(method, f"/index.php?/api/v2/{ep}", json=body, headers={"Content-Type": "application/json"})

    def listify(res, key):
        return res if isinstance(res, list) else res.get(key, [])

    try:
        projects = listify(call("GET", "get_projects"), "projects")
    except ApiError as e:
        sys.exit(f"{ERR} {e}\n     Enable the API: Administration → Site Settings → API → Enable API (and session/key auth).")
    proj = next((p for p in projects if p["name"].lower() == name.lower()), None)
    if not proj:
        proj = call("POST", "add_project", {"name": name, "suite_mode": 1,
                                            "announcement": "ShopPay demo project for QAForge"})
        print(f"{OK} created project {name}")
    else:
        print(f"{OK} project {name} exists (id {proj['id']})")
    pid = proj["id"]
    suites = listify(call("GET", f"get_suites/{pid}"), "suites")
    suite_id = suites[0]["id"] if suites else None
    q = f"&suite_id={suite_id}" if suite_id else ""
    sections = {s["name"]: s["id"] for s in listify(call("GET", f"get_sections/{pid}{q}"), "sections")}
    titles = {c["title"] for c in listify(call("GET", f"get_cases/{pid}{q}"), "cases")}
    prios = {p["name"].lower(): p["id"] for p in call("GET", "get_priorities")}
    tmpl = next((t["id"] for t in call("GET", f"get_templates/{pid}") if "text" in t["name"].lower()), None)
    added = 0
    for module, title, prio in S.TESTRAIL_TITLES:
        if title in titles:
            continue
        if module not in sections:
            body = {"name": module}
            if suite_id:
                body["suite_id"] = suite_id
            sections[module] = call("POST", f"add_section/{pid}", body)["id"]
        case = {"title": title, "custom_steps": f"1. Open the relevant ShopPay screen\n2. {title}",
                "custom_expected": "Behaviour matches the title"}
        pr = prios.get({"P1": "critical", "P2": "high", "P3": "medium"}[prio])
        if pr:
            case["priority_id"] = pr
        if tmpl:
            case["template_id"] = tmpl
        call("POST", f"add_case/{sections[module]}", case)
        added += 1
    print(f"{OK} {added} test cases added ({len(titles)} already existed). Open: {base}/index.php?/projects/overview/{pid}")


# ---------------------------------------------------------------------------------- Jenkins
def seed_jenkins() -> None:
    print("\n[Jenkins]")
    base, job = os.getenv("JENKINS_URL", "http://localhost:8080"), os.getenv("JENKINS_JOB", "shoppay-ui-tests")
    api = Api(base, os.getenv("JENKINS_USER", ""), os.getenv("JENKINS_API_TOKEN", ""))
    info = api.get("/api/json", params={"tree": "mode,nodeDescription"})
    print(f"{OK} connected to Jenkins ({info.get('nodeDescription', 'controller')})")
    py = Path(sys.executable).as_posix()
    script = (ROOT / "sample-app" / "Jenkinsfile").read_text(encoding="utf-8")
    script = (script.replace("__SAMPLE_APP_DIR__", (ROOT / "sample-app").as_posix())
              .replace("__PYTHON__", py)
              .replace("__QUARANTINE_FILE__", (DATA / "mock_state" / "quarantine.json").as_posix()))
    script = "\n".join(l for l in script.splitlines() if not l.startswith("//"))
    config = f"""<?xml version='1.1' encoding='UTF-8'?>
<flow-definition plugin="workflow-job">
  <description>ShopPay UI tests (Playwright). Created by QAForge seed-real. Reports to QAForge via webhook.</description>
  <keepDependencies>false</keepDependencies>
  <definition class="org.jenkinsci.plugins.workflow.cps.CpsFlowDefinition" plugin="workflow-cps">
    <script>{escape(script)}</script>
    <sandbox>true</sandbox>
  </definition>
  <disabled>false</disabled>
</flow-definition>"""
    headers = {"Content-Type": "application/xml"}
    try:
        api.request("POST", "/createItem", params={"name": job}, data=config.encode(), headers=headers, raw=True)
        print(f"{OK} created job {job}")
    except ApiError as e:
        if "already exists" in str(e) or "400" in str(e):
            api.request("POST", f"/job/{job}/config.xml", data=config.encode(), headers=headers, raw=True)
            print(f"{OK} updated job {job}")
        else:
            raise
    print(f"{OK} Jenkins ready: {base}/job/{job}/   Run 'Build Now' while `python scripts/dev.py dev` is running.")


# ------------------------------------------------------------------------------ GitHub Actions (cloud CI)
GH_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
SKIP_DIRS = {"__pycache__", ".git", "_history", ".pytest_cache", "reports", "test-results", ".playwright-mcp", ".venv", "venv"}


def _gh() -> tuple[str, Api]:
    repo = os.getenv("GITHUB_REPO", "")
    if "/" not in repo:
        raise ApiError("GITHUB_REPO must look like owner/name (check .env)")
    if not os.getenv("GITHUB_ACTIONS_TOKEN"):
        raise ApiError("GITHUB_ACTIONS_TOKEN is empty (check .env)")
    return repo, Api(os.getenv("GITHUB_API_URL", "https://api.github.com"), bearer=os.getenv("GITHUB_ACTIONS_TOKEN", ""))


def sync_sample_app() -> int:
    """Upload the sample app (tests, pipeline, requirements) to the GitHub repo through the REST API — no git, no
    remote, no push needed. Only files whose content changed are sent. Returns the number of files uploaded."""
    repo, api = _gh()
    info = api.get(f"/repos/{repo}", headers=GH_HEADERS)
    if not info.get("permissions", {}).get("push", True):
        raise ApiError("the token cannot write to the repo: give it Contents = Read and write")
    branch = info.get("default_branch", "main")
    remote: dict[str, str] = {}
    try:
        tree = api.get(f"/repos/{repo}/git/trees/{branch}", params={"recursive": "1"}, headers=GH_HEADERS)
        remote = {t["path"]: t["sha"] for t in tree.get("tree", []) if t["type"] == "blob"}
    except ApiError:
        pass                                   # brand-new empty repository
    base, sent = ROOT / "sample-app", 0
    for path in sorted(base.rglob("*")):
        rel = path.relative_to(base)
        if not path.is_file() or SKIP_DIRS & set(rel.parts) or path.suffix in (".pyc", ".log"):
            continue
        data = path.read_bytes()
        key = rel.as_posix()
        if remote.get(key) == hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest():
            continue
        body = {"message": f"QAForge: {'update' if key in remote else 'add'} {key}", "content": base64.b64encode(data).decode()}
        if key in remote:
            body["sha"] = remote[key]
        try:
            api.request("PUT", f"/repos/{repo}/contents/{key}", json=body, headers=GH_HEADERS)
        except ApiError as e:
            if "403" in str(e) and key.startswith(".github/workflows/"):
                raise ApiError("GitHub needs the token permission **Workflows: Read and write** to create the pipeline file. "
                               "GitHub → Settings → Developer settings → Fine-grained tokens → your token → Permissions → "
                               "Repository permissions → Workflows → Read and write → Update. Then run this command again.") from e
            raise
        sent += 1
    print(f"{OK} {sent} file(s) uploaded to {repo}" if sent else f"{OK} {repo} is already up to date")
    return sent


def seed_github() -> None:
    print("\n[GitHub Actions]")
    repo, api = _gh()
    info = api.get(f"/repos/{repo}", headers=GH_HEADERS)
    branch, wf = info.get("default_branch", "main"), os.getenv("GITHUB_WORKFLOW", "ui-tests.yml")
    print(f"{OK} connected to {info['full_name']} ({'private' if info.get('private') else 'public'}, branch {branch})")
    if branch != os.getenv("GITHUB_BRANCH", "main"):
        print(f"{WARN} the default branch is '{branch}' — set GITHUB_BRANCH={branch} in .env")
    sync_sample_app()
    started = 0
    for i in range(2):                          # two runs → pass/fail history for flaky-test detection
        for attempt in range(8):                # GitHub needs a few seconds to index a brand-new workflow file
            try:
                api.request("POST", f"/repos/{repo}/actions/workflows/{wf}/dispatches", json={"ref": branch},
                            headers=GH_HEADERS, raw=True)
                started += 1
                break
            except ApiError as e:
                if attempt == 7:
                    print(f"{WARN} could not start a run automatically ({str(e)[:120]}). Start one in the Actions tab.")
                    break
                time.sleep(5)
        time.sleep(3)
    print(f"{OK} {started} run(s) started: https://github.com/{repo}/actions  (~2 minutes each)")


SYSTEMS = {"jira": ("ATLASSIAN_MODE", "cloud", seed_jira), "confluence": ("ATLASSIAN_MODE", "cloud", seed_confluence),
           "testrail": ("TESTRAIL_MODE", "real", seed_testrail), "jenkins": ("CI_MODE", "jenkins", seed_jenkins),
           "github": ("CI_MODE", "github", seed_github)}

if __name__ == "__main__":
    if sys.argv[1:] == ["github-push"]:
        try:
            sync_sample_app()
        except ApiError as e:
            print(f"{ERR} {e}")
            sys.exit(1)
        sys.exit(0)
    wanted = sys.argv[1:] or list(SYSTEMS)
    ran = False
    for name in wanted:
        var, val, fn = SYSTEMS[name]
        if not sys.argv[1:] and os.getenv(var, "mock").lower() != val:
            print(f"\n[{name}] skipped ({var} is not '{val}' in .env)")
            continue
        try:
            fn()
            ran = True
        except ApiError as e:
            print(f"{ERR} {name}: {e}")
    if ran:
        print("\nNext: python scripts/dev.py reset   (re-ingests from the real systems)")
