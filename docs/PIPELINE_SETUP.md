# Pipeline setup (one time): GitHub Actions → Azure

This turns on the pipeline in `.github/workflows/`. You do these steps **once**. Do them in order, one at a time, and check the "You should see" line before moving on.

> **Not run end to end.** The workflows were written and their syntax checked, but they have not run on GitHub yet. Expect to fix one or two small things on the first run. The troubleshooting list at the end covers the likely ones.

## What you are building

```
pull request ──► CI (lint, secrets scan, audits, tests, build)
              └► Evals (only if agents / prompts / llm / evals / policy.yaml changed)  ──► scorecard comment on the PR
merge to main ─► CI ─► (Evals if AI code changed) ─► build images ─► Trivy scan ─► push to Azure Container Registry
              ─► deploy to STAGING ─► smoke test ─► ⏸ a person approves ─► deploy to PRODUCTION ─► smoke test
nightly 02:00 ─► Evals on main (the baseline that pull requests are compared with)
```

**No keys are stored in GitHub for Azure.** GitHub proves who it is to Azure with a short-lived token (OIDC), and Azure gives it only the permissions you grant below. The model keys for the eval gate sit in Azure Key Vault and are read the same way.

| Workflow | File | Runs when |
|---|---|---|
| CI | `ci.yml` | every pull request; also called by Release |
| Evals | `evals.yml` | PRs touching `backend/app/agents/**`, `backend/app/llm/**`, `evals/**`, `policy.yaml`; nightly; by hand |
| Release | `release.yml` | every push to `main` |
| Deploy | `deploy.yml` | called by Release; by hand for a **rollback** |

Two Azure identities, so the eval job can never touch your servers:

| Identity | Can do | Used by |
|---|---|---|
| `qaforge-deploy` | push images to the registry, run a command on the two VMs | Release, Deploy |
| `qaforge-evals` | read secrets named `eval-*` in one Key Vault | Evals |

## Before you start
- A GitHub account and the code in a GitHub repository (step 1).
- The Azure CLI (`az`) and `git` on your laptop, and `az login` done. Use **Git Bash** (or WSL): the commands below are bash.
- An Azure subscription where you may create resources **and** assign roles (Owner, or Contributor + User Access Administrator). If a platform team controls this, send them this page.
- The first VM from [AZURE_DEPLOYMENT.md](AZURE_DEPLOYMENT.md) already running (this becomes production).

Cost: Container Registry Basic is about 5 USD per month. A second small VM for staging costs like the first one. Key Vault is cents. GitHub Actions is free for public repositories and has a free monthly allowance for private ones.

---

## Part 1: GitHub

### Step 1. Put the code on GitHub
Skip if it is already there. The folder you work in is not a git repository yet.
```bash
cd /d/vscode/qaforge
git init -b main
git add .
git status          # read the list: .env, data/ and .venv/ must NOT appear (they are in .gitignore)
```
Only continue when `.env` is not listed. Then create an empty **private** repository on github.com (no README), and:
```bash
git commit -m "Initial commit"
git remote add origin https://github.com/OWNER/REPO.git
git push -u origin main
```
You should see: the files on github.com. From here on, replace `OWNER/REPO` with yours everywhere.

### Step 2. Make the pipeline's checks required
GitHub → repository → **Settings → Rules → Rulesets → New branch ruleset**. Target `main`. Turn on **Require a pull request before merging** and **Require status checks to pass**, and add these checks (they appear after the first pull request has run once): `Static checks`, `Backend tests`, `Frontend build`. Turn on **Block force pushes**.
You should see: a PR cannot be merged until the checks are green.

(The eval check is deliberately not "required": it only runs when AI code changed, and GitHub treats a check that did not run as missing.)

---

## Part 2: Azure

Open a terminal and set the values you will reuse. Choose your own names; the registry and vault names must be **globally unique**, letters and digits only for the registry.
```bash
export RG=rg-qaforge                      # the resource group from AZURE_DEPLOYMENT.md
export LOC=centralindia
export ACR=qaforgeacr12345                # change the digits; 5-50 lowercase letters/digits
export KV=kv-qaforge-12345                # change the digits; 3-24 letters, digits, dashes
export GH=OWNER/REPO                      # your GitHub repository
export SUB=$(az account show --query id -o tsv)
export TENANT=$(az account show --query tenantId -o tsv)
echo $SUB $TENANT
```
You should see: two IDs. If you open a new terminal later, run the block again.

### Step 3. Create the container registry
```bash
az acr create -g $RG -n $ACR --sku Basic --admin-enabled false -l $LOC
export ACR_ID=$(az acr show -n $ACR --query id -o tsv)
```
`--admin-enabled false` matters: it means there is no shared registry password at all.
You should see: JSON with `"loginServer": "<name>.azurecr.io"`.

### Step 4. Let the production VM pull images (managed identity)
The VM gets its own identity, so it never needs a registry password.
```bash
export VM_PROD=vm-qaforge
az vm identity assign -g $RG -n $VM_PROD
PROD_PRINCIPAL=$(az vm show -g $RG -n $VM_PROD --query identity.principalId -o tsv)
az role assignment create --assignee-object-id $PROD_PRINCIPAL --assignee-principal-type ServicePrincipal --role AcrPull --scope $ACR_ID
```
Now put the Azure CLI on the VM (the deploy script uses it to log in to the registry):
```bash
ssh azureuser@YOUR-PROD-DNS-NAME "curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash && az --version | head -1"
```
You should see: an `azure-cli` version line.

### Step 5. Create the staging VM
Staging is a second, smaller copy, so a bad release is caught before production. Repeat sections 2 to 6 of [AZURE_DEPLOYMENT.md](AZURE_DEPLOYMENT.md) with these changes:
- VM name `vm-qaforge-staging`, size `Standard_B2s`, DNS name `qaforge-yourname-staging`.
- In its `.env`, a **different** `DOMAIN`, and its own new `QAFORGE_SECRET_KEY`, tokens and bootstrap token (never reuse production secrets).
- Use demo mode for Jira/TestRail/GitHub on staging. Staging should not write to real systems.
- You do not need to copy the zip or run `docker compose up --build`: the pipeline delivers the files and the images. Just make sure the folder `~/qaforge/deploy` exists with your `.env` in it (`mkdir -p ~/qaforge/deploy`, then create `.env`, mode 600).

Then repeat step 4 for it:
```bash
export VM_STG=vm-qaforge-staging
az vm identity assign -g $RG -n $VM_STG
STG_PRINCIPAL=$(az vm show -g $RG -n $VM_STG --query identity.principalId -o tsv)
az role assignment create --assignee-object-id $STG_PRINCIPAL --assignee-principal-type ServicePrincipal --role AcrPull --scope $ACR_ID
ssh azureuser@YOUR-STAGING-DNS-NAME "curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash"
```
The production VM already has `~/qaforge/deploy/.env` from the first deployment; leave it as it is. The pipeline only adds two lines to it (`QAFORGE_REGISTRY`, `QAFORGE_TAG`).

### Step 6. Create the deploy identity (`qaforge-deploy`) with OIDC
```bash
DEPLOY_APP=$(az ad app create --display-name qaforge-deploy --query appId -o tsv)
az ad sp create --id $DEPLOY_APP >/dev/null
DEPLOY_SP=$(az ad sp show --id $DEPLOY_APP --query id -o tsv)
echo "AZURE_CLIENT_ID = $DEPLOY_APP"
```
Tell Azure which GitHub jobs may log in as it. Each line is one allowed "subject". Three are needed: the build job on `main`, and the two deploy environments.
```bash
for S in "ref:refs/heads/main" "environment:staging" "environment:production"; do
  az ad app federated-credential create --id $DEPLOY_APP --parameters "{
    \"name\": \"gh-$(echo $S | tr ':/' '--')\",
    \"issuer\": \"https://token.actions.githubusercontent.com\",
    \"subject\": \"repo:$GH:$S\",
    \"audiences\": [\"api://AzureADTokenExchange\"]}" >/dev/null
done
az ad app federated-credential list --id $DEPLOY_APP --query "[].subject" -o tsv
```
You should see: three lines starting `repo:OWNER/REPO:`.

Give it only what it needs:
```bash
az role assignment create --assignee-object-id $DEPLOY_SP --assignee-principal-type ServicePrincipal --role AcrPush --scope $ACR_ID
for VM in $VM_PROD $VM_STG; do
  az role assignment create --assignee-object-id $DEPLOY_SP --assignee-principal-type ServicePrincipal \
    --role "Virtual Machine Contributor" --scope $(az vm show -g $RG -n $VM --query id -o tsv)
done
```

### Step 7. Create the Key Vault and the eval identity (`qaforge-evals`)
```bash
az keyvault create -g $RG -n $KV -l $LOC --enable-rbac-authorization true
export KV_ID=$(az keyvault show -n $KV --query id -o tsv)
# you need permission to write secrets
az role assignment create --assignee-object-id $(az ad signed-in-user show --query id -o tsv) --assignee-principal-type User --role "Key Vault Secrets Officer" --scope $KV_ID

EVAL_APP=$(az ad app create --display-name qaforge-evals --query appId -o tsv)
az ad sp create --id $EVAL_APP >/dev/null
EVAL_SP=$(az ad sp show --id $EVAL_APP --query id -o tsv)
az ad app federated-credential create --id $EVAL_APP --parameters "{
  \"name\": \"gh-environment-evals\", \"issuer\": \"https://token.actions.githubusercontent.com\",
  \"subject\": \"repo:$GH:environment:evals\", \"audiences\": [\"api://AzureADTokenExchange\"]}" >/dev/null
az role assignment create --assignee-object-id $EVAL_SP --assignee-principal-type ServicePrincipal --role "Key Vault Secrets User" --scope $KV_ID
echo "EVALS_AZURE_CLIENT_ID = $EVAL_APP"
```
Role assignments can take a minute or two to take effect.

### Step 8. Put the model settings in the Key Vault
The eval gate calls real models. Each setting is one secret named `eval-` + the variable name from your local `.env`, in lower case with dashes:

| Local `.env` name | Key Vault secret name |
|---|---|
| `GENAILAB_BASE_URL` | `eval-genailab-base-url` |
| `GENAILAB_API_KEY` | `eval-genailab-api-key` |
| `AZURE_FOUNDRY_ENDPOINT` | `eval-azure-foundry-endpoint` |
| `AZURE_FOUNDRY_API_KEY` | `eval-azure-foundry-api-key` |
| `AZURE_DEPLOYMENT`, `AZURE_DEPLOYMENT_FAST`, … | `eval-azure-deployment`, `eval-azure-deployment-fast`, … |
| `GROQ_API_KEY`, `GEMINI_API_KEY` | `eval-groq-api-key`, `eval-gemini-api-key` |

Add the ones you use locally. Type each value at the prompt; it is not echoed and not stored in your shell history:
```bash
read -rsp "value for eval-azure-foundry-api-key: " V; echo
az keyvault secret set --vault-name $KV --name eval-azure-foundry-api-key --value "$V" -o none; unset V
```
Repeat for each secret. Use a key meant for evals (its own quota and budget), not your production key. Never paste a key into chat or a file in the repository.
You should see: `az keyvault secret list --vault-name $KV --query "[].name" -o tsv` lists your `eval-*` names.

> **Network:** the eval job runs on a GitHub-hosted machine on the public internet. A model endpoint that is only reachable inside a company network (for example TCS GenAI Lab) will not work from it. Use an Azure Foundry or other public endpoint for evals, or use a self-hosted runner inside that network.

---

## Part 3: GitHub settings

### Step 9. Repository variables
These are IDs, not secrets, so they are **Variables**. GitHub → **Settings → Secrets and variables → Actions → Variables → New repository variable**. Print the values first:
```bash
echo "AZURE_TENANT_ID=$TENANT"; echo "AZURE_SUBSCRIPTION_ID=$SUB"; echo "AZURE_CLIENT_ID=$DEPLOY_APP"
echo "EVALS_AZURE_CLIENT_ID=$EVAL_APP"; echo "ACR_NAME=$ACR"; echo "KEY_VAULT_NAME=$KV"
```
Create one variable for each of those six lines (name before the `=`, value after).

### Step 10. Environments
GitHub → **Settings → Environments → New environment**. Create three:

1. **`evals`**: no settings needed. (Under *Deployment branches and tags* you may leave "All".)
2. **`staging`**: under *Deployment branches*, choose "Selected branches" → `main`. Add these **environment variables**:
   - `AZURE_RESOURCE_GROUP` = your resource group (`rg-qaforge`)
   - `AZURE_VM_NAME` = `vm-qaforge-staging`
   - `APP_URL` = `https://<your staging DNS name>`
3. **`production`**: *Selected branches* → `main`. Turn on **Required reviewers** and add yourself (or, better, a second person; "prevent self-review" is available if you have a team). Add the same three variables with the production values (`vm-qaforge`, `https://<your production DNS name>`).

This is the approval step: the pipeline stops before production until a reviewer clicks **Approve**.

If your VM's compose folder is not `/home/azureuser/qaforge/deploy`, also add a repository variable `VM_DEPLOY_DIR` with the real path (the last folder must be named `deploy`, so Docker keeps using the same data volume).

### Step 11. (Optional) Run QAForge's own release gate on this repository
Add repository variable `QAFORGE_URL` (your production URL) and a repository **secret** `QAFORGE_GATE_TOKEN` (the same value as in the server's `.env`). Pull requests then also get the QAForge release-gate verdict. Without `QAFORGE_URL` that job is skipped.

---

## Part 4: First run

### Step 12. Try it
1. Make a pull request (any small change). You should see **Static checks**, **Backend tests**, **Frontend build** running under the PR's *Checks* tab.
2. Change something under `backend/app/agents/` in another PR. **Evals** runs too and posts a scorecard comment. The first one has no "vs main" numbers until a nightly run has finished on `main`: start one now from **Actions → Evals → Run workflow** (branch `main`).
3. Merge to `main`. Open **Actions → Release** and watch: build → staging → smoke test → it pauses at **production** → click **Review deployments → Approve**.
4. Open your production URL. You should see the sign-in page.

### Rollback
**Actions → Deploy → Run workflow**: choose `production`, paste the **full commit SHA** of the last good version (shown on any earlier Release run, and as the image tag in the registry), run it, approve it. If a new version does not become healthy within about three minutes, the deploy step already switches back to the previous tag by itself and fails the run.
```bash
az acr repository show-tags -n $ACR --repository qaforge-api --orderby time_desc --top 5 -o tsv
```

### Daily use
- The registry keeps every image. Delete old ones sometimes: `az acr repository delete -n $ACR --image qaforge-api:<sha>`.
- Dependabot opens weekly update PRs (including for the actions used here). Merge them after CI is green.
- Rotate model keys by setting a new value for the same secret name in Key Vault; nothing in GitHub changes.

---

## Optional: Foundry safety (nightly)
`.github/workflows/foundry-safety.yml` runs Azure AI Foundry's safety evaluators (violence, hate/unfairness, sexual, self-harm, protected material, indirect attack) and the AI Red Teaming Agent against QAForge's Ask-QA every night at 03:00 India time. It does nothing until you complete these steps.

1. **Create a Foundry project** in a region that supports the red-teaming agent and the risk-and-safety evaluators (Microsoft lists a short set of regions, for example East US 2, Sweden Central, France Central, Switzerland West; check the current list). Use a project with demo data only.
2. **Let the eval identity use it.** In the portal: your Foundry project, Access control (IAM), Add role assignment, role **Azure AI User**, assign to `qaforge-evals`. (CLI: `az role assignment create --assignee-object-id $EVAL_SP --assignee-principal-type ServicePrincipal --role "Azure AI User" --scope <project resource id>`.)
3. **Add the repository variable** `AZURE_AI_PROJECT` with the project endpoint, shaped like `https://<account>.services.ai.azure.com/api/projects/<project>` (copy it from the project's Overview page).
4. Run it once: **Actions, Foundry safety, Run workflow**. Open the run summary for the scorecard.

The thresholds are the `foundry.*` entries in `evals/thresholds.yaml` (each explained there). The red-teaming agent and several evaluators are marked *experimental* by Microsoft and the SDK is pinned to `>=1.18,<2`; if a nightly fails with "no attack-success-rate summary", the SDK output changed and `parse_scorecard` in `evals/azure_safety.py` needs a look.

### Seeing CI results on the Evals page
CI jobs use throw-away databases, so their scores are not in the Evals page's trends by themselves. Download a run's scorecard artifact and import it into the database you look at:
```bash
gh run download <run-id> -n eval-scorecard -D scorecards          # or -n foundry-scorecard
python scripts/ci/import_scorecard.py scorecards/scorecard.json --when 2026-12-09T20:30:00
```
`python scripts/dev.py evals` on your own machine writes its rows directly.

---

## What each check does and where it fails
| Check | Fails when | Fix |
|---|---|---|
| ruff | unused imports, undefined names, syntax errors (rules in `ruff.toml`) | `ruff check . --fix` |
| pip-audit / npm audit | a dependency has a known vulnerability (npm: high and critical only) | update the package; Dependabot PRs help |
| gitleaks | a key-like string is in the code **or its history** | remove it, **rotate the key**, then add an allow-rule in `.gitleaks.toml` only if it is a false alarm |
| tsc / frontend build | a type error or build error | same as locally: `cd frontend && npm run build` |
| backend tests | a test fails (offline, fake model) | `python scripts/dev.py test` |
| Evals | a metric is below `evals/thresholds.yaml`, an eval crashed, or a metric did not run | read the scorecard comment, then the job log |
| Trivy | a HIGH or CRITICAL vulnerability with a fix available in the image | rebuild on a newer base image or bump the package |
| Smoke test | the API or web is down, sign-in is **not** enforced, or port 8000 is reachable from outside | `docker compose logs api` on the VM |

## Troubleshooting
- **`AADSTS70025` / "no matching federated identity record":** the subject does not match. The error shows the exact subject GitHub sent. Compare it with `az ad app federated-credential list --id $DEPLOY_APP`. Typos in `OWNER/REPO`, or a job without an environment, are the usual causes. Names are case-sensitive.
- **`AuthorizationFailed` on `az vm run-command`:** the role assignment is missing or still propagating. Wait two minutes and re-run the failed job.
- **Deploy log says "Azure CLI missing on the VM" or `az acr login` fails:** repeat step 4 or 5 for that VM (identity assigned, role `AcrPull`, CLI installed).
- **"`.env` missing in …":** the VM's compose folder or `.env` is not where `VM_DEPLOY_DIR` says.
- **Smoke test says "sign-in is enforced" failed:** the server's `.env` has `QAFORGE_AUTH` off. The compose file sets it on; check nothing overrides it.
- **Trivy cannot download its database (rate limit):** re-run the job later.
- **Evals: "No secrets named eval-\*":** the names in step 8 are wrong, or the role is still propagating.
- **Evals skip on a PR:** pull requests from forks never get model keys. This is intentional.
- **Nobody can approve production:** you must be listed under *Required reviewers* of the `production` environment.

## Security notes
- No Azure keys exist in GitHub. Only IDs (variables) do. The tokens last for the one job.
- The deploy identity can push images and run commands on two named VMs only. The eval identity can only read `eval-*` secrets. Neither can change roles or create resources.
- Images are scanned **before** they are pushed, so a vulnerable image never reaches the registry.
- The deploy step runs a command through Azure, so SSH on the VMs can stay limited to your own IP address.
- Add `.github/` to a CODEOWNERS file so changes to the pipeline need your review. A pipeline change can change what runs with production access.
