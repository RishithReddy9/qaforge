# Deploying QAForge on Azure (first deployment, one server)

> **Deploying with the pipeline? Do not follow this page.** Follow [PIPELINE_SETUP.md](PIPELINE_SETUP.md) instead: it starts from zero and the pipeline does the first deployment. This page is for deploying by hand.

This is the simplest safe setup for a first deployment: **one Linux virtual machine** running three containers (web UI, API, and a proxy that provides HTTPS). It matches how QAForge is built today: SQLite databases on a disk, background workflows inside the API process, and tool servers started as child processes. All of these need exactly one API instance with a persistent disk.

> Not tested end to end: the Dockerfiles and compose file were written and checked for syntax, but I could not run Docker where they were written. Expect to fix a small thing or two on the first build. The troubleshooting section lists the likely ones.

## 0. Before you start (ask, don't guess)
- **Permission.** Ask your cloud/platform team for a resource group (or subscription) and a role that lets you create VMs. Many companies require an approved landing zone, a naming standard, tags and a security review.
- **Data.** QAForge sends Jira stories and code snippets to the model endpoint. Confirm your data rules allow that for the endpoint you use (your approved Azure/GenAI Lab one).
- **Network.** Decide who may open the site: the whole internet (not recommended), your office/VPN IP range only (recommended), or private-only behind your corporate network. Steps below use "my office/VPN IP only".
- **Name.** Easiest: an Azure DNS name like `qaforge-yourname.centralindia.cloudapp.azure.com`. Or ask for a company domain name pointing at the VM.

## 1. What changed in the code for the cloud
| Change | Why |
|---|---|
| `backend/Dockerfile`, `frontend/Dockerfile`, `.dockerignore` | package the app |
| `deploy/docker-compose.yml`, `deploy/Caddyfile`, `deploy/.env.example` | run it with automatic HTTPS; only ports 80 and 443 are exposed |
| `frontend/app/lib/api.ts` | the web app now talks to the same address it was loaded from (`/api/...`), so there is no cross-site cookie problem and no hard-coded `localhost:8000` |

Nothing else in the application had to change. The sign-in system already supports HTTPS cookies, the first-admin token and proxy headers.

## 2. Create the server (Azure CLI)
Install the Azure CLI on your laptop, then:

```bash
az login
az group create -n rg-qaforge -l centralindia
az vm create -g rg-qaforge -n vm-qaforge --image Ubuntu2204 --size Standard_B2ms \
  --admin-username azureuser --generate-ssh-keys --public-ip-sku Standard \
  --public-ip-address-dns-name qaforge-yourname --os-disk-size-gb 64
```
Pick a unique DNS name. Note the `publicIpAddress` and your full name: `qaforge-yourname.centralindia.cloudapp.azure.com`.

Open only what is needed. SSH only from your office/VPN range (replace `YOUR.IP/32`):
```bash
az network nsg rule create -g rg-qaforge --nsg-name vm-qaforgeNSG -n ssh   --priority 100 --destination-port-ranges 22  --source-address-prefixes YOUR.IP/32 --access Allow --protocol Tcp
az network nsg rule create -g rg-qaforge --nsg-name vm-qaforgeNSG -n https --priority 110 --destination-port-ranges 443 --source-address-prefixes Internet --access Allow --protocol Tcp
az network nsg rule create -g rg-qaforge --nsg-name vm-qaforgeNSG -n http  --priority 120 --destination-port-ranges 80  --source-address-prefixes Internet --access Allow --protocol Tcp
```
Ports 80 and 443 are open to the internet here on purpose: the free certificate (Let's Encrypt, issued and renewed by Caddy) is verified from the internet, and renewals repeat every ~60 days. The app itself is protected by sign-in and MFA.

**If your company does not allow a public site:** do not use this proxy setup as is. Ask the platform team for a private network option (VPN or private endpoint, with a company-issued certificate), and replace Caddy's automatic certificate with that certificate. Restricting 80/443 to your IP range will make certificate issuance and renewal fail.

Remove any default rule that allows SSH from anywhere (`az network nsg rule list -g rg-qaforge --nsg-name vm-qaforgeNSG -o table`).

## 3. Prepare the server
```bash
ssh azureuser@qaforge-yourname.centralindia.cloudapp.azure.com
sudo apt-get update && sudo apt-get install -y ca-certificates curl unzip
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker azureuser && exit        # log in again so the group applies
```

## 4. Copy QAForge to the server
From your laptop (the zip I gave you):
```bash
scp qaforge.zip azureuser@qaforge-yourname.centralindia.cloudapp.azure.com:~
ssh azureuser@... "mkdir -p qaforge && unzip -q qaforge.zip -d qaforge"
```
(Better long term: put the code in your company Git and `git clone` on the server.)

## 5. Configure
```bash
cd ~/qaforge/deploy
cp .env.example .env && chmod 600 .env
python3 -c "import secrets;print(secrets.token_urlsafe(48))"   # run 5 times, one value for each secret
nano .env
```
Fill in at least: `DOMAIN`, `QAFORGE_SECRET_KEY`, `QAFORGE_BOOTSTRAP_TOKEN`, and your model settings (copy the model/Azure keys from your local `.env`, **not** by pasting them into chat). Keep Jira/GitHub in demo mode until the site works; set them later on the Connections page.

Do not lose `QAFORGE_SECRET_KEY`: it decrypts the stored MFA secrets.

## 6. Start it
```bash
docker compose --env-file .env up -d --build      # first build takes several minutes
docker compose ps                                  # all three should be "running" / "healthy"
docker compose logs -f api                         # Ctrl+C to leave
```
Open `https://qaforge-yourname.centralindia.cloudapp.azure.com`. The first visit shows the admin setup page. Enter the `QAFORGE_BOOTSTRAP_TOKEN` there, create the admin and set up MFA.

## 7. Check it works
1. Sign out and sign in with MFA.
2. Admin → Users: add a tester and a lead.
3. Open Stories, generate tests for a story and confirm the approval appears in the Review queue.
4. As the tester, confirm the code steps show "Send approval request to lead".
5. Try `http://<ip>:8000` from outside: it must NOT answer.

## 8. Connect real systems
Setup page: Jira/Confluence, GitHub, models. For pull requests the server needs a **clone of the application repository**:
```bash
docker compose exec api git clone https://github.com/OWNER/REPO.git /repo
```
then set `CODE_REPO_PATH=/repo` and `GITHUB_REPO=OWNER/REPO` in `.env` and `docker compose up -d`. The GitHub token needs Contents + Pull requests write for that one repo only (no Workflows).

## 8a. Azure AI services and the Metrics page (all optional)
**Trust → Metrics → Azure services** shows what is on and which settings are missing. Traces go to Application Insights only;
**Operations → Observability** has a button that sends a test trace and says whether Azure accepted it. Create the resource in the Azure portal,
copy its endpoint and key (or connection string) into `.env`, and restart.

| Service | What QAForge uses it for | `.env` settings |
|---|---|---|
| Azure AI Content Safety | Prompt Shields, text moderation, groundedness, protected material | `GUARDRAIL_PROVIDER=both`, `CONTENT_SAFETY_ENDPOINT`, `CONTENT_SAFETY_KEY` |
| Azure AI Language | personal-data detection on top of the local rules | `GUARDRAIL_PROVIDER=both`, `AZURE_LANGUAGE_ENDPOINT`, `AZURE_LANGUAGE_KEY` |
| Application Insights | traces of every workflow, agent, model call and tool call | `APPLICATIONINSIGHTS_CONNECTION_STRING` |
| Azure AI Foundry evaluations | safety evaluators and the AI red-teaming agent against Ask-QA | `AZURE_AI_PROJECT`, then `pip install -r backend/requirements-foundry.txt` and `python evals/azure_safety.py` |
| Azure OpenAI / Foundry models | fallback model on every tier | `AZURE_FOUNDRY_ENDPOINT`, `AZURE_FOUNDRY_API_KEY`, `AZURE_DEPLOYMENT` |

`GUARDRAIL_PROVIDER=both` keeps the local rules and adds Azure; if Azure cannot be reached the local rules decide.
Text is redacted locally before it is sent to Azure.

**Cost figures** are token counts multiplied by the list prices in `backend/app/llm/models.yaml`, so they can differ from your invoice.
Edit the prices to match your rate card (the change then needs approval on the Governance page). If your Azure deployment name does not
contain the model name, set `AZURE_PRICE_IN_PER_M` and `AZURE_PRICE_OUT_PER_M`.

## 9. Backups (do this before real use)
All state is in the `qaforge-data` volume (databases, evidence, encryption key).
- Turn on **Azure Backup** for the VM (portal → VM → Backup), or take disk snapshots on a schedule.
- Also copy the data off the server nightly. Simple version (cron on the VM):
  ```bash
  docker run --rm -v deploy_qaforge-data:/data -v ~/backups:/out alpine tar czf /out/qaforge-$(date +%F).tgz -C /data .
  ```
  Stop the API for a second first, or accept that a very busy moment could capture a half-written write. Test a restore once.

## 10. Updating
With the pipeline set up ([PIPELINE_SETUP.md](PIPELINE_SETUP.md)), updates arrive by merging to `main`; the manual way below still works.

```bash
cd ~/qaforge && (copy the new files over) && cd deploy && docker compose --env-file .env up -d --build
```
Data is kept (it is in a volume). Never run `docker compose down -v`: the `-v` deletes the data.

## 11. Hardening checklist
- [ ] SSH only from your IP, password login off (default with keys), automatic OS updates (`sudo apt install unattended-upgrades`).
- [ ] Only 80/443 open (SSH only from your range). API port 8000 is not published (it isn't in the compose file). If the company forbids a public site, see section 2.
- [ ] `QAFORGE_AUTH=on`, MFA enforced for all roles, strong admin password, bootstrap token set.
- [ ] Secrets only in `deploy/.env` (mode 600), not in Git. Later: Azure Key Vault.
- [ ] Rotate any key that was ever pasted in chat or an email.
- [ ] Alerts: Azure Monitor on VM CPU/disk, and an uptime check on `https://<domain>/api/auth/status`.
- [ ] Review who can SSH or has Azure access to the VM; they can read the data.
- [ ] Do not disable TLS verification. If the model endpoint uses a company CA, add that CA certificate to the container instead.

## 12. Cost (rough, check the Azure calculator)
A `Standard_B2ms` VM plus 64 GB disk and a public IP is typically in the low tens of USD per month in India regions, plus model usage. Stop (deallocate) the VM when not in use to save compute cost; data stays on the disk.

## Troubleshooting
- **Certificate not issued:** port 80/443 must reach the VM from the internet during issuance; check `docker compose logs proxy`.
- **Setup page asks for a token, you didn't set one:** set `QAFORGE_BOOTSTRAP_TOKEN` in `.env`, then `docker compose up -d`.
- **Login loops or "unauthenticated" after sign-in:** the site must be opened over `https://` at the same domain as `DOMAIN`; `QAFORGE_COOKIE_SECURE=true` needs HTTPS.
- **Frontend still calls localhost:8000:** rebuild the web image without cache (`docker compose build --no-cache web`); the address is fixed at build time.
- **A tool server fails to start:** `docker compose logs api` shows it; the container uses Python 3.12 and has git, but not Node or browsers, so the Playwright UI tests do not run in this setup.

## Later: when one VM is not enough
Moving to Azure Container Apps or App Service, running several API copies, or putting the database on Azure Database for PostgreSQL needs **code changes**: SQLite and the workflow checkpoint store must move to PostgreSQL, and workflow execution must be safe across several workers. Do not put the SQLite files on Azure Files (network share): SQLite locking is unreliable there. For a team-sized internal tool, the single VM is a sound choice for a long time.
