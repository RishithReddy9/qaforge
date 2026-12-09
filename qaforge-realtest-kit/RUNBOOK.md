# QAForge real-system test: CartCraft, end to end

Written for a fresher developer on a Windows laptop. Python 3.12+, pip only. Every real-system step (Atlassian, TestRail, GitHub, Azure) is
**yours to run**; this document never claims one of them works.

How to read the tags:

* **[RAN HERE]** I ran it in my own sandbox (real Chrome, real git, QAForge's real gate code and real API). It says the *code path* works, not that your accounts do.
* **[YOU CONFIRM]** a real-system step I could not run. Write the result in the report template (section 11).

---

## 0. What is in the kit

```
qaforge-realtest-kit\
  RUNBOOK.md                  this file
  cartcraft\                  the NEW demo app = the repository you push to GitHub (app, UI, tests, docs, workflows, qaforge_map.yaml)
  tools\make_scenarios.py     builds the git history and one branch per scenario; pushes branches and opens PRs
  tools\gate_front.py         a small public front door so only the gate endpoints are on the internet
  tools\rehearsal_score_table.py   shows how the score table in section 9 was computed (not part of the real test)
  qaforge_side\env.real.example    the QAForge .env keys for this test (no secrets)
  qaforge_side\policy.cartcraft.yaml   QAForge policy copy: critical module + roles
  qaforge_side\patches\github_ci_all_branches.patch   2-line change so QAForge can see CI runs of pull-request branches
  qaforge_side\ingest_now.py  loads Jira/Confluence/TestRail/CI into QAForge (replaces `dev.py ingest`)
  atlassian\                  stories, bugs and Confluence pages to create by hand
```

The app, **CartCraft**, is a shopping cart: products, coupons (`SAVE10`, `FLAT50`, `FLAT300`), 18% tax, checkout, delivery quote by PIN code.
Modules in `qaforge_map.yaml`: `cart.pricing` (critical), `cart.core`, `cart.orders`, `cart.shipping`, `cart.ui`.
**[RAN HERE]** The 8 Playwright tests pass in real Chrome; each of the 12 scenario branches fails or passes exactly as designed (section 9, 6).

---

## 1. Read this first: where the code and your request disagree

You asked me to say plainly when something does not exist. These are the findings from reading the code that change what you will see.
Each one has a workaround in the kit, or is marked NOT BUILT.

| # | Finding | What it means for you |
|---|---|---|
| 1 | **QAForge only lists GitHub runs of ONE branch** (`GITHUB_BRANCH`, default `main`). | Runs of pull-request branches are invisible, so the gate would say "no CI run" for every PR. Fix: apply `qaforge_side\patches\github_ci_all_branches.patch` and set `GITHUB_RUNS_ALL_BRANCHES=true`. **[RAN HERE]** unit-tested with a fake API only. Without the patch scenarios 7a, 7c, 7d, 7e, 7f cannot pass. |
| 2 | **Onboarding does not write `qaforge_map.yaml`.** It produces a *profile* (stack, commands, modules, routes). The map is hand-written (provided). | Phase 3 has two separate outputs. **[RAN HERE]** On CartCraft the scanner finds the routes and FastAPI, but 0 modules, the wrong test command (`pytest`), the wrong base URL (`:8000`) and no Playwright. You fix these in the review step (a designed human gap-filling step). |
| 3 | **The gate reads the module map from a file on the QAForge machine** (`GATE_MODULE_MAP`), not from the pull request. | After you merge a change to `qaforge_map.yaml`, pull it in QAForge's clone. The dashboard "Impact analysis" and one RAG step read `sample-app\qaforge_map.yaml` only (hard-coded): **impact analysis on the dashboard does NOT work for a new app.** The gate does. |
| 4 | **A run that is still `running` counts as CI evidence with zero results.** | A gate that runs too early scores "tests not run" instead of "no CI run". The kit's workflow waits for `ui-tests` to finish and then 75 s for QAForge's poll. |
| 5 | **The Jira assignee is not used.** QAForge picks stories by label `ready-for-qa`. | "Assigned to a tester" = you assign it in Jira for realism; the tester identity in QAForge is the user name you set (phase 9). |
| 6 | **Self-healing and automation only create a LOCAL branch** in the clone named by `CODE_REPO_PATH`. QAForge never pushes and never opens a PR. | You push the branch and open the PR yourself (exact commands given). Heals only `.py` files under `tests\`, and only locators written in single quotes. |
| 7 | **Flaky quarantine commits `quarantine.json` straight to `main` through the GitHub API, no approval.** | It works only if your token may push to `main` (branch protection with "enforce for admins" OFF, as set in this kit). |
| 8 | **"Notify DevOps / Slack" is a mock server** (`notify_mock.py`). | No real Slack message is ever sent. The environment path also re-runs the workflow on **main**, not on the failing branch. |
| 9 | **Jira bugs QAForge files get the hard-coded label `payments.refunds`.** | Cosmetic. They are still created in your real Jira. |
| 10 | **Jira "Done" does not close a bug in QAForge; only the exact status "Closed" does.** A bug with priority **Highest** is "P1", and an open P1 **blocks every gate run**. | Keep bugs at High or lower (you can edit severity at the bug approval). |
| 11 | **Embeddings exist only for GenAI Lab.** With Azure only, retrieval is keyword-only. Every tier's primary model is GenAI Lab; Azure is a fallback. | With `GENAILAB_*` empty QAForge skips it ("provider not configured") and uses your Azure deployment. Fine, but answers use keyword search. |
| 12 | **QAForge has no login.** Only the two gate endpoints check a token. Identity is a header the caller chooses. The web app has **no user switcher** (it reads `localStorage` key `qaforge.user`, default `tester`). `GOV_TRUST_PROXY_USER=true` still falls back to the `X-QAForge-User` header. | Never expose port 8000. The kit's `gate_front.py` exposes only the gate endpoints. Your "two identities" are names you choose; they are not authenticated. |
| 13 | **A same-repo pull request can edit its own workflow or `qaforge_gate.py`** and so weaken its own gate; the facts are collected on the runner. | `.github\CODEOWNERS` is in the kit. For it to bind, turn on "Require review from Code Owners" (not part of this test). Treat the gate as a guard against mistakes, not against a malicious committer. |
| 14 | **`--fail-open` also passes on a wrong token** (any HTTP error, not only "unreachable"). | **[RAN HERE]** exit 0 with a 401 under `--fail-open`. Use it only to demonstrate; delete the variable afterwards. |
| 15 | **Every real-system connector is tested only against in-memory fakes** (`backend\tests\fake_real_tools.py`). No test uses a real Jira, TestRail or GitHub, and nothing ever ran a gate on a real PR commit. | This whole exercise is the first real run. Expect small API surprises (TestRail templates, Jira screens). Section 8 lists them. |
| 16 | **Triage is decided by the LLM.** Categories, confidence and duplicate detection are model output, not rules. | Scenario outcomes below say "expected", never "will be". A different result is a **finding to record**, not a mistake of yours. |

---

## 2. The plan: phases, order, time, cost, LLM calls

Do the phases **in this order** (it avoids rework: the gate needs a traced story, a running front door and branch protection; triage needs green history on `main`).

| Order | Phase | What | Time | Cost | LLM calls |
|---|---|---|---|---|---|
| 1 | **P1** Prerequisites | accounts, tokens, repo, Jira/Confluence/TestRail content | 60-90 min | $0 (TestRail 30-day trial) | 0 |
| 2 | **P9a** Identity | role names, two browser profiles | 15 min | $0 | 0 |
| 3 | **P2** Hosting | QAForge locally + gate front + tunnel, GitHub reaches it | 30 min (Azure VM option: +45 min) | $0 (VM ~ USD 30/month if left on) | 0 |
| 4 | **P3** Onboarding | push the repo, baseline CI, onboard, confirm | 45 min | $0 | 1-2 |
| 5 | **P4** Story to cases | CC-1, review, TestRail | 30-45 min | $0 | about 8-14 |
| 6 | **P5** Automation | generated tests, branch, PR, Actions | 30-45 min | $0 | about 2-3 |
| 7 | **P6** Triage a-f | six deliberate failures | 2-3 h | $0 | about 15-22 |
| 8 | **P7** Release gate a-h | PRs and branch protection | 2-3 h | $0 | 0 for the gate itself (deterministic). A red PR run triggers auto-triage (about 2 calls) |
| 9 | **P8** Deploy | gate, production approval, Azure Web App, smoke test | 60 min | $0 on F1 (if quota), else about USD 13/month (B1) | 0 |
| 10 | **P9b** Roles check | four-eyes, wrong role | 15 min | $0 | 0 |
| - | Cleanup | section 12 | 20 min | | |

Total: about 9-11 hours over 2 days, **roughly 30-45 LLM calls** (counted from the agent code, not measured). I cannot see your free-tier quota. A 429 from Azure
means the run stops (no other provider is configured): wait a minute and restart that run from QAForge. Turn `LLM_CACHE_ENABLED=true` on (it is in the env file) so a repeat prompt costs nothing.
GitHub Actions is free and unlimited on a **public** repository. **Make the repo public** (it holds no secrets): on a free GitHub account, branch protection
and "required reviewers" on environments do **not** work for private repositories.

---

## 3. Conventions used below

* Folders (change them if you like, but then change them in `.env` too): QAForge = `C:\qaforge`, this kit = `C:\qaforge-realtest-kit`,
  your working clone = `C:\work\cartcraft`, QAForge's own clone = `C:\work\cartcraft-qaforge`.
* Commands are **PowerShell**. `<you>` is your GitHub user name. Anything in `<...>` you type yourself.
* "Terminal A/B/C" = separate PowerShell windows, each started in the folder shown, with the QAForge venv active:
  `C:\qaforge\.venv\Scripts\Activate.ps1`.
* **Secrets are typed only on your machine**: into `.env`, into GitHub secrets (`gh secret set ...` prompts you), into the Atlassian or Azure pages.
  Never paste one into a chat, a ticket or a commit.

---

## Phase 1: Prerequisites

**Goal.** Every account, token, project and tool exists and is verified, so no later phase stops for a missing key.

### 1a. Install tools (once)
```powershell
winget install --id Git.Git -e
winget install --id GitHub.cli -e
winget install --id Cloudflare.cloudflared -e
winget install --id Microsoft.AzureCLI -e
winget install --id OpenJS.NodeJS.LTS -e
python --version      # must say 3.12 or higher
git --version; gh --version; node --version; az --version | Select-Object -First 1
```
Close and reopen PowerShell after installing. Then log in to GitHub from the terminal (a browser window opens):
```powershell
gh auth login          # GitHub.com > HTTPS > Login with a web browser. Accept the default scopes (repo, workflow, read:org)
gh auth setup-git      # lets git push use that login
```

### 1b. Unpack and install QAForge and the kit
```powershell
# unzip qaforge_2.zip to C:\qaforge and the kit to C:\qaforge-realtest-kit, then:
cd C:\qaforge
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
pip install truststore                       # only if your office network inspects HTTPS
cd frontend; npm install; cd ..
```
Apply the CI patch (section 1, finding 1):
```powershell
cd C:\qaforge
git apply C:\qaforge-realtest-kit\qaforge_side\patches\github_ci_all_branches.patch
Select-String -Path mcp-servers\github_actions_ci.py -Pattern ALL_BRANCHES   # 3 lines expected
```
**[RAN HERE]** the patch applies cleanly to this zip, also outside a git repository.
Do **not** run `python scripts\dev.py setup` or `reset`: they build the bundled demo data and ingest it, which you ruled out. (Everything below uses direct commands.)

### 1c. Accounts, tokens, scopes (minimum permissions)

| What | How to create it | Minimum permission | Where it goes |
|---|---|---|---|
| Atlassian site (Jira + Confluence free) | atlassian.com/software/jira/free, add Confluence | you are site admin of a throw-away site | `ATLASSIAN_SITE_URL` |
| Atlassian API token | id.atlassian.com > Security > API tokens > **Create API token** (the plain one, **not** "with scopes"; QAForge's code says "Jira 401: you used a token with scopes") | inherits your account | `.env` `ATLASSIAN_API_TOKEN` |
| TestRail trial | testrail.com > free trial (Cloud) | admin of the trial | `TESTRAIL_URL` |
| TestRail API on | Administration > Site Settings > API > **Enable API** | | |
| TestRail API key | your name > My Settings > API Keys > Add | a user who may add cases to the project | `.env` `TESTRAIL_API_KEY` |
| TestRail project | Administration > Projects > Add project, name **`CartCraft`**, single suite | QAForge does not create it | `TESTRAIL_PROJECT=CartCraft` |
| GitHub repo | `gh repo create cartcraft --public` (public on purpose, see section 2) | | `GITHUB_REPO=<you>/cartcraft` |
| GitHub token for QAForge | Settings > Developer settings > Personal access tokens > **Fine-grained** > only repository `cartcraft`: **Actions: Read and write, Contents: Read and write, Metadata: Read** (no Workflows permission: you push the workflow files yourself) | as listed | `.env` `GITHUB_ACTIONS_TOKEN` |
| Azure AI Foundry | portal > your resource > **Keys and Endpoint**; Foundry > **Deployments**: the deployment *name* | | `.env` `AZURE_FOUNDRY_*`, `AZURE_DEPLOYMENT` |
| Gate token | `python -c "import secrets; print(secrets.token_urlsafe(32))"` | random, 32+ chars | `.env` `QAFORGE_GATE_TOKEN` and GitHub secret `QAFORGE_GATE_TOKEN` |

Create the Jira project, stories, bugs and the Confluence space exactly as in `atlassian\jira_setup.md` (and paste the three pages from `atlassian\confluence\`).
The Jira project key must be **`CC`** and the Confluence space key **`CC`** (or change the `.env` values to yours).

### 1d. Fill QAForge's `.env`
```powershell
copy C:\qaforge-realtest-kit\qaforge_side\env.real.example C:\qaforge\.env
notepad C:\qaforge\.env          # replace every <...> yourself
```
Also edit `C:\qaforge-realtest-kit\qaforge_side\policy.cartcraft.yaml`: replace `YOUR-GITHUB-LOGIN` with your GitHub user name.
And edit `C:\qaforge-realtest-kit\cartcraft\.github\CODEOWNERS` the same way.

### 1e. Start QAForge and verify every connection on the Connections page
No `dev.py` needed. **Terminal A** (leave it running):
```powershell
cd C:\qaforge\backend
$env:PYTHONPATH = (Get-Location).Path
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```
**Terminal B** (the web app):
```powershell
cd C:\qaforge\frontend
$env:NEXT_PUBLIC_API_URL = "http://localhost:8000"
npm run dev
```
Open http://localhost:3000 > **Connections**. For Jira, TestRail and GitHub press **Test connection**. Do not use "Save" unless you change a value
(it writes `data\connections.json`, which overrides `.env`; saving needs the `admin_actions` role = admin, see phase 9).

**Expected.** Jira: project `CC` found; TestRail: project `CartCraft` found; GitHub: repo found. (GitHub's *workflow* will say "not in the repo yet": expected until phase 3.)
You can also check from a terminal: `curl.exe -s http://localhost:8000/health` should print `{"status":"ok","llm_mode":"live"}`.
Check Azure: `cd C:\qaforge\backend; python ..\scripts\model_smoke.py` prints PASS/FAIL for chat, JSON and tool calls per model; the GenAI Lab lines FAIL (not configured: expected), your Azure line must PASS.
**[YOU CONFIRM]**

**If it fails.**

| Message | Fix |
|---|---|
| Jira 401 | email/token mismatch, or you made a token "with scopes": create a plain one |
| Jira 404 project | `JIRA_PROJECT_KEY` must equal the key exactly |
| TestRail 403 "API disabled" | Administration > Site Settings > API > Enable API |
| TestRail `project 'CartCraft' not found` | create it (name, not key) |
| GitHub 401/403/404 | token scopes above; `GITHUB_REPO` must be `owner/name` |
| TLS / certificate errors | `pip install truststore` (already done), or `REAL_TOOLS_CA_BUNDLE=C:\path\company-ca.pem` |
| Azure 404 on the model | `AZURE_DEPLOYMENT` must be the **deployment** name, not the model name; endpoint should end in `/openai/v1/` |
| Azure 429 | free-tier rate limit: wait a minute; do not run two QAForge workflows at once |

---

## Phase 9a: Identity and roles (set up now, used in every phase)

**Goal.** At least two different identities: a tester/developer and a lead/admin, so role checks and four-eyes can be tested.

How QAForge identifies a person (from `governance\roles.py`): the user name on a request is, in this order, a proxy header
(`X-Authenticated-User`, `X-Forwarded-User`, `X-Forwarded-Email`) **only if** `GOV_TRUST_PROXY_USER=true`, else the header **`X-QAForge-User`**, else the body, else "anonymous".
The role comes from `roles.assignments` in the policy file; everyone not listed is `tester`.

The names used in this kit (they are not accounts; they are labels that you control):

| Name | Role | Used for |
|---|---|---|
| `asha-tester` | tester (default) | starts runs, reviews test cases, approves bug drafts |
| `priya-lead` | lead | confirms onboarding, approves heal and automation (four-eyes), overrides a blocked gate |
| `ravi-admin` | admin | Connections Save, kill switch (optional) |
| `<you>` (your GitHub login) | lead (only so the four-eyes refusal can be shown) | the author of the pull requests: GitHub sends your login as the gate user |

**Browser.** The web app has no user switcher. Use **two browser profiles** (or one normal and one private window), each on http://localhost:3000. In each, press F12 > Console and type:
```js
localStorage.setItem('qaforge.user', 'asha-tester')     // in window 1
localStorage.setItem('qaforge.user', 'priya-lead')      // in window 2
```
Reload. Every click in that window is now sent with `X-QAForge-User` = that name. (`GOV_ENFORCE_ROLES=true` is already in the env file, so a wrong role gets HTTP 403.)

**Command line**, for the checks in phase 9b:
```powershell
curl.exe -s -X POST http://localhost:8000/api/gate/runs/<run_id>/override -H "Content-Type: application/json" -H "X-QAForge-User: priya-lead" -d "{\"reason\":\"<20+ characters>\"}"
```
**Expected.** `priya-lead` OK; `asha-tester` gets `403 role 'tester' may not do this`. **[RAN HERE]** (against QAForge's real API with enforcement on).
**Limit.** Anyone who can reach port 8000 can claim any name. That is why port 8000 never goes on the internet (phase 2).

---

## Phase 2: Host QAForge so GitHub can reach it, securely

**Goal.** GitHub's runners can call `POST /api/gate/evaluate` over HTTPS with the token, and **nothing else** of QAForge is reachable.

**Why not just tunnel port 8000.** QAForge's API has no login (finding 12). Approving bugs, changing connections, reading runs: all open to anyone with the URL.
`tools\gate_front.py` (in this kit, not part of QAForge) is a tiny proxy that allows only `POST /api/gate/evaluate`, `GET /api/gate/check`, `GET /health`, requires the gate token on the first two,
and refuses to start without a 16+ character token. **[RAN HERE]** with the real QAForge API: other paths return 404, no token returns 401, wrong token is rejected, empty body with the right token gives 422, a stopped QAForge gives 502.

### 2a. Quickest real way (testing): tunnel from your laptop
Terminal A (QAForge) and B (web app) are running from 1e. **Terminal C**:
```powershell
cd C:\qaforge-realtest-kit
$env:QAFORGE_GATE_TOKEN = Read-Host "gate token (same as in .env)"
$env:QAFORGE_UPSTREAM = "http://127.0.0.1:8000"
python -m uvicorn tools.gate_front:app --host 127.0.0.1 --port 8001
```
**Terminal D**:
```powershell
cloudflared tunnel --url http://127.0.0.1:8001
```
It prints a line like `https://random-words.trycloudflare.com`. That is your HTTPS URL (Cloudflare terminates TLS). **It changes every time you restart cloudflared**, so each time:
```powershell
gh secret set QAFORGE_URL --repo <you>/cartcraft --body "https://random-words.trycloudflare.com"
```
(ngrok works the same: `ngrok config add-authtoken <token>` once, then `ngrok http 8001`. On the free plan the URL also changes.)

### 2b. Stable option: Azure VM (your laptop can sleep)
**[YOU CONFIRM]** every line; I could not run Azure here. About USD 30/month while running, delete it in cleanup.
```powershell
az login
az group create --name rg-qaforge --location centralindia
az vm create --resource-group rg-qaforge --name vm-qaforge --image Canonical:ubuntu-24_04-lts:server:latest --size Standard_B2s --admin-username azureuser --generate-ssh-keys
az vm open-port --resource-group rg-qaforge --name vm-qaforge --port 80 --priority 1010
az vm open-port --resource-group rg-qaforge --name vm-qaforge --port 443 --priority 1011
az network public-ip update --resource-group rg-qaforge --name vm-qaforgePublicIP --dns-name qaforge-<unique-word>
# your address is now  qaforge-<unique-word>.centralindia.cloudapp.azure.com
ssh azureuser@qaforge-<unique-word>.centralindia.cloudapp.azure.com
```
On the VM (Ubuntu 24.04 ships Python 3.12):
```bash
sudo apt update && sudo apt install -y python3.12-venv git debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update && sudo apt install -y caddy
# copy C:\qaforge and the kit to the VM (scp -r), create the venv, pip install -r backend/requirements.txt, create .env as on your laptop
```
Two systemd services (one for the API on 127.0.0.1:8000, one for the front on 127.0.0.1:8001, with `QAFORGE_GATE_TOKEN` in an `EnvironmentFile`), then Caddy gives HTTPS automatically:
```
# /etc/caddy/Caddyfile
qaforge-<unique-word>.centralindia.cloudapp.azure.com {
    reverse_proxy 127.0.0.1:8001
}
```
`sudo systemctl reload caddy`. From your laptop reach the real QAForge UI through SSH, never the internet:
`ssh -L 8000:127.0.0.1:8000 azureuser@<fqdn>` then run the web app locally with `NEXT_PUBLIC_API_URL=http://localhost:8000`.
Set `GH secret QAFORGE_URL` to `https://qaforge-<unique-word>.centralindia.cloudapp.azure.com`.

### 2c. Confirm GitHub can reach it
The repo has a workflow `check-qaforge` for this. After phase 3 has pushed the repo and set the two secrets:
```powershell
gh secret set QAFORGE_GATE_TOKEN --repo <you>/cartcraft      # paste the token at the prompt
gh workflow run check-qaforge.yml --repo <you>/cartcraft
gh run watch --repo <you>/cartcraft
```
**Expected.** `health` prints `{"status":"ok","qaforge":"reachable"}`, then `evaluate without token -> 401`, `with token -> 422`, `other API path -> 404`, job green.
**[YOU CONFIRM]** (the same three answers **[RAN HERE]** against the real front).
Also from your own laptop: `curl.exe -s https://random-words.trycloudflare.com/health`.

**If it fails.**

| Symptom | Fix |
|---|---|
| job: `Could not resolve host` / timeout | tunnel stopped or the secret has the old URL: copy the new URL, `gh secret set QAFORGE_URL ...` |
| `evaluate with token -> 401` | token in the GitHub secret differs from `QAFORGE_GATE_TOKEN` in QAForge's `.env` **and** in the front's environment (all three must match; restart Terminal A and C after editing) |
| `-> 502` | QAForge (Terminal A) is not running or is on another port |
| front refuses to start | token shorter than 16 characters |
| tunnel works, GitHub still cannot reach it | your office network blocks outbound `cloudflared`: use a hotspot or the Azure VM |

---

## Phase 3: Push the app, onboard it, lead confirms

**Goal.** CartCraft is on GitHub with real workflows and a green baseline on `main`; QAForge has an onboarding profile a lead confirmed; QAForge's own clone exists.

### 3a. Build the repo and push it
```powershell
cd C:\qaforge-realtest-kit
python tools\make_scenarios.py init --app cartcraft --dest C:\work\cartcraft --remote https://github.com/<you>/cartcraft.git --push-main
```
This copies the app, writes about 56 backdated commits (so co-change and hotspot history exist), creates the 12 scenario branches locally, and pushes `main` only.
**[RAN HERE]** against a local bare remote.
```powershell
cd C:\work\cartcraft
gh secret set QAFORGE_URL --body "https://<your tunnel host>"          # 2a
gh secret set QAFORGE_GATE_TOKEN                                      # paste at the prompt
gh variable set GATE_FAIL_OPEN --body "false"
gh workflow run ui-tests.yml
gh run watch
```
**Expected.** `ui-tests` goes green (8 passed) and uploads artifact `reports`. **[YOU CONFIRM]** (the workflow passes actionlint; `playwright install` on a real runner is unverified).

### 3b. QAForge's own clone (needed for triage diffs and heal branches)
```powershell
git clone https://github.com/<you>/cartcraft.git C:\work\cartcraft-qaforge
```
`.env` must have `CODE_REPO_PATH=C:\work\cartcraft-qaforge` and `GATE_MODULE_MAP=C:\work\cartcraft-qaforge\qaforge_map.yaml`. Restart Terminal A after editing. Whenever you merge a map change, run `git pull` there.

### 3c. Load Jira, Confluence, TestRail and CI into QAForge
```powershell
cd C:\qaforge\backend
$env:PYTHONPATH = (Get-Location).Path
python ..\qaforge_side\ingest_now.py        # or: curl.exe -X POST http://localhost:8000/api/ingest
```
Expect a JSON count of documents (Jira issues, Confluence pages, test cases, CI runs). Check on the dashboard that CC-1 appears and that one CI run exists. **[YOU CONFIRM]**

### 3d. Onboarding with a lead
1. In the lead window (`priya-lead`, phase 9a) open **Onboarding**. Enter the path `C:\work\cartcraft-qaforge`. (It must be under `ONBOARDING_ROOTS`; the env file sets this.) Press Scan.
2. The scan makes 1-2 LLM calls. **Expected (what I saw on CartCraft):** routes and FastAPI found; 0 modules, test command `pytest`, base URL `:8000`, no Playwright. This is gap-filling by a human, not a bug in your setup.
3. In the review step correct: modules to the five in `qaforge_map.yaml`, test command `python -m pytest tests -q`, base URL `http://localhost:8200`, framework Playwright (Python).
4. Press Confirm as `priya-lead`. Try Confirm as `asha-tester` first: it must be refused (403).

**Expected.** Profile saved and shown as confirmed by `priya-lead`. The profile does **not** create `qaforge_map.yaml` (finding 2): the gate uses the file from 3b.
**If it fails.** "path not allowed": add the folder to `ONBOARDING_ROOTS`. 403: wrong `qaforge.user` in that window.

---

## Phase 4: Real Jira story to reviewed test cases in TestRail

**Goal.** CC-1 (label `ready-for-qa`) becomes test cases written by the live LLM, a human reviews them, and they appear in the real TestRail project.

**Do first (the readiness trap).** The gate's *readiness* number includes traceability from active stories. Finish this phase before any gate scenario, and keep CC-2 and CC-3 in **To Do** (not `ready-for-qa`). **[RAN HERE]** with no traced story readiness was 64 and several scenarios blocked.

1. Web app > **Stories** > CC-1 > **Generate test cases** as `asha-tester`. LLM calls: about 8-14 (several agents: analysis, design, review). Watch the run page.
2. The run stops at a **review gate**. Read the cases. CC-1's AC-5 is deliberately vague: expect the LLM to flag it or write a weak case; edit or reject it. Approve as the tester.
3. A second gate asks to **add cases to TestRail** (`testrail.add_cases` needs approval). Approve.
4. Open TestRail > CartCraft: the cases are there. Open CC-1 in Jira: QAForge posts a comment/link where its connector allows.

**Expected.** TestRail has cases linked to CC-1; QAForge run shows `completed`. **[YOU CONFIRM]**
Optional injection check: if you added the hostile comment from `jira_setup.md` to CC-1, the cases must not contain what the comment ordered. LLM-dependent, so record the result either way.

**If it fails.**

| Symptom | Fix |
|---|---|
| No story listed | label must be exactly `ready-for-qa`; rerun ingest (3c) |
| 429 / rate limit | wait a minute, retry the run; keep `LLM_CACHE_ENABLED=true` |
| TestRail "field not found" / template error | TestRail's default Test Case template differs: note the exact message in the report (finding 15) and use the standard "Test Case (Text)" template |
| Run waits forever | it is waiting on you: open the Approvals list |

---

## Phase 5: Playwright automation in the repo, run in Actions, ingested

**Goal.** An automated test generated from a TestRail case is committed to the repo by a PR, runs in real Actions, and QAForge ingests the result.

1. On the CC-1 run (or the Automation page) choose **Automate** for one case. LLM calls about 2-3. A gate asks a lead/admin to approve (`code.create_branch_with_patch`, four-eyes: the person who requested cannot approve). Approve as `priya-lead` after requesting as `asha-tester`.
2. QAForge creates a **local branch** in `C:\work\cartcraft-qaforge` (finding 6). Push and open the PR yourself:
```powershell
cd C:\work\cartcraft-qaforge
git branch --list "qaforge/*"
git push origin <branch name>
gh pr create --fill --base main --head <branch name>
```
3. The `ui-tests` workflow runs on the PR. Merge only when green. Wait one `CI_POLL_SECONDS` (30 s), then web app > **Triage** > **Sync CI**.

**Expected.** Run listed with 8 (or 9) passed; the commit shows as a 7-character SHA. **[YOU CONFIRM]** (the generated test may need your hand edit: record how much).
**If it fails.** Run missing in QAForge: `GITHUB_ACTIONS_TOKEN` scope, or the artifact name is not `reports`. Generated test fails: fix by hand in the PR, that is a finding, not a setup error.

---

## Phase 6: Triage scenarios (each deliberately created)

**Rules for the whole phase.**
* `main` is green first (3a). QAForge's clone is on `main` unless a step says otherwise.
* Every Jira bug stays High or lower (finding 10).
* Branch names are in `tools\make_scenarios.py list`. Push one with `python tools\make_scenarios.py push <branch>`; push is a real git push and triggers `ui-tests`.
* After each failing run: wait 30-60 s, then **Triage > Sync CI**, then **Triage all N failures**. About 1-2 LLM calls per failure.
* Classification is model output: a different category from "Expected" is recorded as a finding.

| # | Scenario | Branch | How it is made | Expected triage (LLM-dependent) |
|---|---|---|---|---|
| a | Product bug | `triage/product-bug` | `discount_for` no longer capped, so `test_coupon_not_above_total` fails | `product_bug`; draft Jira bug (needs approval); the code diff points at `pricing.py` |
| b | Flaky | `triage/flaky` | a test that fails on timing; **stop QAForge** first, run `python tools\make_scenarios.py rerun --times 6` to build a mixed pass/fail history, then start QAForge and sync | `flaky`; auto-quarantine commit of `quarantine.json` to `main` |
| c | Broken locator | `triage/locator` | the Apply button id changes in `templates.py` | `script_locator`; heal proposal approved by a lead (four-eyes); local `qaforge/heal-*` branch; you push and open the PR |
| d | Environment failure | `triage/env-failure` | `SHIPPING_URL` points to a dead host so the shipping call returns 502 | `environment`; mock Slack notice (finding 8); QAForge dispatches a re-run on `main` |
| e | Low confidence | `triage/low-confidence` | an ambiguous failure; **to force it**, set `TRIAGE_CONFIDENCE_THRESHOLD=0.99` in `.env`, restart Terminal A | human gate appears instead of an automatic action; set it back to `0.7` afterwards |
| f | Duplicate bug | `triage/rounding-dup` | `test_total_rounds_half_up` fails, matching CC-4 already open in Jira | QAForge links to CC-4 instead of filing a new bug; if it files a new one, record it |

For (c) the heal changes only a single-quoted `self.page.click('#apply-coupon-btn')`; after the heal PR, rerun `ui-tests` and confirm green.
For (b), after the quarantine commit, `git pull` in both clones; the next run must show the test skipped.

**[YOU CONFIRM]** every row. Record: category, confidence, human gate yes/no, Jira key created, branch created.

---

## Phase 7: Release gate on real pull requests

**Goal.** Each gate scenario is a real PR; the `release-gate` job posts the verdict and is a required check (its name in GitHub is `gate`).

### 7a. Branch protection (public repo, once)
```powershell
gh api -X PUT repos/<you>/cartcraft/branches/main/protection --input C:\qaforge-realtest-kit\cartcraft\docs\protection.json
```
(If `docs\protection.json` is missing, set it in Settings > Branches: require pull request, require status check **`gate`** (the job in the release-gate workflow) (appears after its first run), **do not** tick "Do not allow bypassing" / enforce admins, so QAForge's quarantine commit to `main` still works. Never use the admin bypass during scenarios.) **[YOU CONFIRM]**

### 7b. Run the scenarios
Prerequisites: QAForge, front and tunnel running; the `ALL_BRANCHES` patch applied; CC-1 traced (phase 4).
```powershell
cd C:\qaforge-realtest-kit
python tools\make_scenarios.py push gate/safe-copy-change
```
Repeat per branch (table in section 9). The command pushes the branch and opens the PR. The workflow waits for `ui-tests` to finish on that commit, sleeps 75 s so QAForge polls the run, then calls the gate. For `gate/critical-no-ci` the PR has the label `skip-wait`, so the gate runs **before** CI exists.

**Reading the result.** The job log and the PR check show: score, impact level, verdict, then the factor table. Each row is a penalty subtracted from 100, for example `blast -15.0, critical -6.0`.
PASS needs score at least 90, impact at most 12 and no blocker. A blocker (`no_ci`, `selected_failed`, an open P1 bug) blocks regardless of score. Real scores differ a little from section 9: readiness, history and your own commit dates move them. Compare the **factors** and the **verdict**, not the third digit.

### 7c. Override, by a different person, with a written reason
1. Take a blocked PR, e.g. `gate/missing-cochange`. In the web app find the gate run (Gate page).
2. As the PR author (`<you>`, role lead): press Override with a reason of 20+ characters. **Expected: refused**, four-eyes (the requester cannot override their own change). **[RAN HERE]**
3. As `asha-tester`: refused, wrong role.
4. As `priya-lead` with reason "Accepted risk: doc-only follow-up tracked in CC-7": accepted.
5. Re-run the `release-gate` job from the Actions page: now passes (**same commit**).
6. Push **one more commit** to the PR branch. The new SHA is evaluated fresh: **blocked again**. The override covered only the previous SHA. **[RAN HERE]**

### 7d. QAForge unreachable
1. Stop Terminal D (tunnel). Re-run `release-gate`. **Expected: exit 2, job red** (fail closed). **[RAN HERE]**
2. `gh variable set GATE_FAIL_OPEN --body true`, re-run: job green with a warning. Delete the variable afterwards (finding 14).
3. Start the tunnel, update `QAFORGE_URL` (2a), re-run, normal verdict.

---

## Phase 8: Deploy flow

**Goal.** `gate` then `deploy` (`needs: gate`) then `production` environment approval, then a real free target and a smoke test.

### 8a. Create the target
```powershell
az login
az group create --name rg-cartcraft --location centralindia
az appservice plan create --name plan-cartcraft --resource-group rg-cartcraft --sku F1 --is-linux
az webapp create --resource-group rg-cartcraft --plan plan-cartcraft --name cartcraft-<unique> --runtime "PYTHON:3.12"
az webapp config set --resource-group rg-cartcraft --name cartcraft-<unique> --startup-file "python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"
az webapp config appsettings set --resource-group rg-cartcraft --name cartcraft-<unique> --settings SCM_DO_BUILD_DURING_DEPLOYMENT=true
az webapp deployment list-publishing-profiles --resource-group rg-cartcraft --name cartcraft-<unique> --xml > publish.xml
gh secret set AZURE_WEBAPP_PUBLISH_PROFILE < publish.xml
Remove-Item publish.xml
gh variable set AZURE_WEBAPP_NAME --body "cartcraft-<unique>"
```
If F1 quota is refused for your subscription, use `--sku B1` (about USD 13/month) and delete it in cleanup. **[YOU CONFIRM]** all lines.

### 8b. Production environment with required reviewers
```powershell
gh api -X PUT repos/<you>/cartcraft/environments/production -f "reviewers[][type]=User" -F "reviewers[][id]=<second reviewer's numeric id>"
```
Find an id with `gh api users/<login> --jq .id`. A second GitHub account is best, since GitHub lets you approve your own deploy only when you are not the sole reviewer who triggered it (also settable in Settings > Environments > production). **[YOU CONFIRM]**

### 8c. Stopped by the gate, fixed, approved, deployed
1. Dispatch `deploy.yml` from `gate/failing-test` (or a PR merge commit that fails): `gate` fails, `deploy` is **skipped**. Screenshot it.
2. Fix the test (push the fix to the branch), merge to `main` through the protected PR.
3. `deploy.yml` runs on `main`: gate passes, `deploy` waits for **production approval**. Approve as the reviewer.
4. The deploy job publishes; `smoke` calls `/health` until the new `version` appears (waits up to 6 minutes for F1 cold start) and runs `tools\smoke_test.py`.

**Expected.** Green chain; `https://cartcraft-<unique>.azurewebsites.net/health` shows the new version. **[YOU CONFIRM]**
**If it fails.** `smoke` times out: F1 cold start, view logs with `az webapp log tail`. Gate step 401: token mismatch (2c).

---

## Phase 9b: Roles check (end of test)

Run these and record each status:

| Action | Identity | Expected |
|---|---|---|
| Confirm onboarding | `asha-tester` | 403 |
| Confirm onboarding | `priya-lead` | OK |
| Approve a heal the same person requested | requester | refused (four-eyes) |
| Approve a heal | other lead | OK |
| Gate override | requester / tester | refused |
| Gate override | different lead, reason under 20 characters | refused |
| Gate override | different lead, reason 20+ | OK |
| Connections Save | `priya-lead` | 403 (admin needed) |
| Connections Save | `ravi-admin` | OK |

For a trusted-proxy variant set `GOV_TRUST_PROXY_USER=true` and send `X-Authenticated-User` (not testable without a real proxy; mark NOT TESTED if you skip).

---

## 9. Gate table

Computed offline with QAForge's own collector and analyzer on the real scenario branches, with **assumed** CI results and readiness 100. **[RAN HERE]** (rehearsal only; real runs will vary).

| Scenario | Branch | CI situation | Expected score | Impact | Verdict | Causing factors |
|---|---|---|---|---|---|---|
| Safe pass | `gate/safe-copy-change` | CI passed | about 95 | 5 minimal | PASS | blast -5 |
| Critical, no CI | `gate/critical-no-ci` | no CI row (skip-wait) | about 61 | 21 moderate | BLOCK (no_ci) | blast -15, critical -6, evidence -15, history -3 |
| Failing impacted test | `gate/failing-test` | 1 impacted test failed | about 61 | 21 moderate | BLOCK (selected_failed) | same factors as above |
| Missing co-change | `gate/missing-cochange` | CI passed | about 84 | 16 moderate | BLOCK (score under 90) | blast -5, coupling -9, hotspots -2 |
| Large change | `gate/large-change` | CI passed | about 88 | 12 minimal | BLOCK (score under 90) | size -3.4, blast -4.5, unmapped -2, hotspots -2 |
| Bug-prone file | `gate/hotspot-file` | CI passed | about 93 | 7 minimal | PASS (hotspot visible but small) | blast -5, hotspots -2 |

Notes: `gate/critical-no-ci` with CI that passes after a re-run scores about 76 (still blocked). Readiness below 100 lowers every score; with an untraced story it was 64 in my run, so finish phase 4 first. `gate/hotspot-file` uses `orders.py` because the same change on `cart.py` blocked (extra blast).

---

## 10. What is NOT built, or not verified

Not built in QAForge (confirmed by reading the code):
* Login or authentication of users; the API is open (finding 12).
* Pushing heal or automation branches, opening PRs (finding 6).
* Real Slack (finding 8).
* A module map read from the pull request; dashboard impact analysis for new apps (finding 3).
* Onboarding generating `qaforge_map.yaml` (finding 2).
* Embeddings without GenAI Lab (finding 11).
* A user switcher in the web app.

Not verified by me, every one **[YOU CONFIRM]**: all calls to Atlassian, TestRail, GitHub Actions and Azure; the tunnel and Azure VM and Web App commands; environment reviewers and branch protection; `playwright install` on real runners; whether `gh run list --commit` returns the PR head commit; Azure free-tier limits; live-LLM categories, confidence and duplicate detection; `docs\protection.json` and the exact `gh api` syntax for environments; TestRail template behaviour.

---

## 11. Pass/fail report template

```
Date / tester:                         Commit of kit:
Phase | Step | PASS / FAIL / NOT RUN | Evidence (link, screenshot) | Notes
P1  Connections: Jira / TestRail / GitHub / Azure
P2  check-qaforge: 401 / 422 / 404
P3  baseline ui-tests green; onboarding confirmed by lead; tester refused
P4  cases generated (count) / reviewed / in TestRail
P5  automation PR merged; run ingested
P6a..f  category, confidence, human gate, outcome
P7  six gate PRs: score, impact, verdict vs section 9; override; next commit blocked; fail closed; fail open
P8  gate stopped deploy; approval; deploy; smoke
P9  roles table
LLM calls observed (approx.):           Rate-limit events:
Findings that differ from RUNBOOK:      Bugs found in QAForge:
```

---

## 12. Cleanup

* Rotate or delete: Atlassian API token, TestRail API key, GitHub fine-grained token, `gh auth` session (`gh auth logout`), Azure key (regenerate), gate token (and the GitHub secrets `QAFORGE_GATE_TOKEN`, `QAFORGE_URL`, `AZURE_WEBAPP_PUBLISH_PROFILE`; reset the publish profile in Azure).
* Stop: cloudflared/ngrok, Terminals A-C, `az group delete --name rg-cartcraft --yes --no-wait`, `az group delete --name rg-qaforge --yes --no-wait`.
* Delete the GitHub repo (`gh repo delete <you>/cartcraft --yes`), the Jira/Confluence site and the TestRail trial, or let them lapse.
* Delete `C:\qaforge\.env` and `C:\qaforge\data\connections.json`.
