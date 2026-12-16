# Deploy QAForge with a pipeline, from zero

Follow this from top to bottom, once. At the end, this is how you release:

```
merge a pull request to main
  └► checks ─► evals (only if AI code changed) ─► build + scan
       └► deploy to STAGING + smoke test
            └► ⏸ you click Approve
                 └► deploy to PRODUCTION + smoke test
```

**You never deploy by hand, including the first time.** You create the servers and give them their settings; the pipeline puts the app on them.

**You install nothing on your laptop.** You need two browser tabs: the [Azure portal](https://portal.azure.com) (commands run in Cloud Shell) and [GitHub](https://github.com/RishithReddy9/qaforge). Docker runs on the servers and on GitHub.

Written for a personal Azure account, a public GitHub repository and Azure AI Foundry models. `deploy.yml`, `release.yml` and this guide have not yet been run end to end against a real subscription, so if a step does not show its "You should see" result, stop there and check [Troubleshooting](#troubleshooting).

| Part | What | Where |
|---|---|---|
| [0](#part-0-before-you-start) | Collect what you need | Azure portal |
| [1](#part-1-open-cloud-shell-and-set-your-names) | Open Cloud Shell, choose names | Cloud Shell |
| [2](#part-2-create-the-two-servers) | Create staging and production VMs | Cloud Shell |
| [3](#part-3-create-the-registry-and-prepare-the-servers) | Container registry, Docker on the VMs | Cloud Shell |
| [4](#part-4-give-the-servers-their-settings) | Model keys and secrets on the VMs | Cloud Shell |
| [5](#part-5-let-github-into-azure) | Identities and Key Vault | Cloud Shell |
| [6](#part-6-github-settings) | Variables, environments, approval | GitHub |
| [7](#part-7-test-the-evals) | Run the evals once by hand | GitHub |
| [8](#part-8-first-release) | Merge, approve, open the app | GitHub |
| [9](#part-9-protect-main) | Require checks before merging | GitHub |

---

## Part 0. Before you start

### Cost
This is **not free for ever**. A new Azure free account gives USD 200 of credit for 30 days, which covers this. The "free" 1 GB VM sizes are too small for QAForge, so it uses two VMs with 4 or 8 GB (whichever Azure has available; 8 GB costs more).

Rough estimate if everything runs all month: **USD 70 to 100** (two VMs with disks and IPs, plus about USD 5 for the registry), plus model usage. Check the [Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/) for your region. Set a budget alert now: portal → **Cost Management → Budgets → Add**. [Part "Save money"](#save-money) shows how to stop the VMs.

### Have these ready
Most are already in the `.env` you use to run QAForge locally.

| Value | Looks like | Where to find it |
|---|---|---|
| `AZURE_FOUNDRY_ENDPOINT` | `https://<name>.openai.azure.com/openai/v1/` | Foundry portal → your project |
| `AZURE_FOUNDRY_API_KEY` | a long key | same page |
| `AZURE_DEPLOYMENT` | `gpt-4.1-mini` | the name of your **chat** model deployment |
| `AZURE_SEARCH_ENDPOINT` | `https://<name>.search.windows.net` (no `/` at the end) | portal → your AI Search service → Overview |
| `AZURE_SEARCH_ADMIN_KEY` | a long key | same service → Settings → Keys |
| `AZURE_SEARCH_EMBEDDING_DEPLOYMENT` | `text-embedding-3-large` | the name of your **embedding** model deployment in Foundry |
| `AZURE_SEARCH_EMBEDDING_DIMENSIONS` | `3072` | 3072 for `text-embedding-3-large`, 1536 for `text-embedding-3-small` |

QAForge needs **Azure AI Search and an embedding model**, not only a chat model. If you have no search service: portal → **Create a resource → Azure AI Search**, pricing tier **Free**. If you have no embedding deployment: Foundry portal → **Models → Deploy model → text-embedding-3-large**.

This setup uses two indexes, `qaforge-prod` and `qaforge-test` (staging and evals share the second). QAForge creates them itself. A Free search service allows three indexes in total.

---

## Part 1. Open Cloud Shell and set your names

1. Open [portal.azure.com](https://portal.azure.com) and click the `>_` icon at the top. Choose **Bash**.
2. If it asks about storage, choose **Mount storage account**. **Do not choose "No storage account required"**: your files and SSH key would disappear when the session ends.
3. Paste this. Change `ME` to something short and unique to you (lowercase letters and digits only). Change nothing else.

```bash
ME=rish123                                 # <-- change this

cat > ~/qaforge-vars.sh <<EOF
export RG=rg-qaforge
export LOC=centralindia
export GH=RishithReddy9@135592795/qaforge@1489722059
export VM_PROD=vm-qaforge
export VM_STG=vm-qaforge-staging
export DNS_PROD=qaforge-$ME
export DNS_STG=qaforge-$ME-staging
export ACR=qaforgeacr$ME
export KV=kv-qaforge-$ME
export PROD_HOST=qaforge-$ME.centralindia.cloudapp.azure.com
export STG_HOST=qaforge-$ME-staging.centralindia.cloudapp.azure.com
EOF
source ~/qaforge-vars.sh && echo "Production: https://$PROD_HOST" && echo "Staging:    https://$STG_HOST"
```

You should see: two addresses with your name in them.

> **Cloud Shell signs you out after about 20 idle minutes.** When you come back, run `source ~/qaforge-vars.sh` first, then carry on.

---

## Part 2. Create the two servers

Turn on the Azure services a new subscription may not have enabled yet (takes a few minutes):
```bash
for P in Microsoft.Compute Microsoft.Network Microsoft.ContainerRegistry Microsoft.KeyVault; do
  echo "enabling $P"; az provider register -n $P --wait
done
az group create -n $RG -l $LOC -o table
```

Create both VMs, with only the web ports open to the internet:
```bash
create_vm() {   # usage: create_vm <vm name> <dns name>
  local size out
  if az vm show -g $RG -n $1 -o none 2>/dev/null; then echo "$1 already exists"; else
    for size in Standard_B2s Standard_B2als_v2 Standard_B2ls_v2 Standard_B2as_v2 Standard_B2s_v2 Standard_D2as_v5 Standard_D2s_v5; do
      echo "$1: trying $size ..."
      if out=$(az vm create -g $RG -n $1 --image Ubuntu2204 --size $size \
        --admin-username azureuser --generate-ssh-keys --public-ip-sku Standard \
        --public-ip-address-dns-name $2 --os-disk-size-gb 64 --nsg $1-nsg --nsg-rule NONE -o none 2>&1)
      then echo "$1: created as $size"; break; fi
      # only move on to the next size if this one is unavailable; show any other error
      grep -qiE 'SkuNotAvailable|quota' <<<"$out" || { echo "$out"; return 1; }
    done
    az vm show -g $RG -n $1 -o none 2>/dev/null || { echo "$1: no size worked. Last error:"; grep -iE -m1 'SkuNotAvailable|quota' <<<"$out"; return 1; }
  fi
  az network nsg rule create -g $RG --nsg-name $1-nsg -n web --priority 110 \
    --destination-port-ranges 80 443 --source-address-prefixes Internet --access Allow --protocol Tcp -o none && echo "$1: ready"
}
create_vm $VM_PROD $DNS_PROD
create_vm $VM_STG  $DNS_STG
```

This takes a few minutes. Azure is often out of one VM size in a region, so it tries several (cheapest kinds first) and uses the first one available. You should see: `vm-qaforge: ready` and `vm-qaforge-staging: ready`. It is safe to run again.

- *"no size worked"*: the last error says whether it is capacity (try again in an hour) or your quota (next point).
- *"DNS name is already in use"*: go back to Part 1 and pick another `ME`.
- *"Quota exceeded"*: the message names the limit. Portal → **Quotas** shows what your subscription allows.

Allow SSH from this Cloud Shell session only:
```bash
allow_ssh() {
  local ip=$(curl -4 -s https://ifconfig.me)
  for VM in $VM_PROD $VM_STG; do
    az network nsg rule create -g $RG --nsg-name $VM-nsg -n ssh --priority 100 \
      --destination-port-ranges 22 --source-address-prefixes $ip/32 --access Allow --protocol Tcp -o none
  done
  echo "SSH allowed from $ip"
}
declare -f allow_ssh >> ~/qaforge-vars.sh
allow_ssh
```

> Cloud Shell gets a new IP address in a new session. If `ssh` ever hangs later, run `source ~/qaforge-vars.sh` and then `allow_ssh`.

---

## Part 3. Create the registry and prepare the servers

The registry stores the built app. Each VM gets its own identity so it can download from the registry without a password.

```bash
az acr create -g $RG -n $ACR --sku Basic --admin-enabled false -l $LOC -o table
ACR_ID=$(az acr show -n $ACR --query id -o tsv)

for VM in $VM_PROD $VM_STG; do
  az vm identity assign -g $RG -n $VM -o none
  PRINCIPAL=$(az vm show -g $RG -n $VM --query identity.principalId -o tsv)
  az role assignment create --assignee-object-id $PRINCIPAL --assignee-principal-type ServicePrincipal \
    --role AcrPull --scope $ACR_ID -o none
  echo "$VM can pull images"
done
```

You should see: the registry, then `... can pull images` twice.

Install Docker and the Azure CLI on both VMs (a few minutes each):
```bash
for H in $PROD_HOST $STG_HOST; do
  echo "======== $H"
  ssh -o StrictHostKeyChecking=accept-new azureuser@$H '
    curl -fsSL https://get.docker.com | sudo sh >/dev/null 2>&1
    curl -sL https://aka.ms/InstallAzureCLIDeb | sudo bash >/dev/null 2>&1
    mkdir -p ~/qaforge/deploy
    docker --version; az --version 2>/dev/null | head -1'
done
```

You should see: a `Docker version` line and an `azure-cli` line, for each VM.

---

## Part 4. Give the servers their settings

You type the Azure values **once**, into a temporary file. It is copied to both VMs now, put into Key Vault in Part 5, and deleted at the end of Part 5.

Create the file and open it:
```bash
cat > ~/qaforge-keys.env <<'EOF'
AZURE_FOUNDRY_ENDPOINT=
AZURE_FOUNDRY_API_KEY=
AZURE_DEPLOYMENT=
AZURE_SEARCH_ENDPOINT=
AZURE_SEARCH_ADMIN_KEY=
AZURE_SEARCH_EMBEDDING_DEPLOYMENT=
AZURE_SEARCH_EMBEDDING_DIMENSIONS=3072
EOF
chmod 600 ~/qaforge-keys.env
nano ~/qaforge-keys.env
```

Fill in each value from Part 0, directly after the `=`, with no spaces and no quotes. **Check the last line: `3072` is right for `text-embedding-3-large`. For `text-embedding-3-small`, change it to `1536`.** A wrong number makes the evals fail with "Azure OpenAI embeddings failed". Save with `Ctrl+O`, `Enter`, then leave with `Ctrl+X`.

Now create the `.env` on each VM. This adds the address, the search index and freshly generated secrets (different on each VM):
```bash
make_env() {   # usage: make_env <host> <search index>
  if ssh azureuser@$1 'test -f ~/qaforge/deploy/.env'; then echo "$1 already has a .env, leaving it alone"; return; fi
  {
    cat ~/qaforge-keys.env
    echo "AZURE_SEARCH_INDEX=$2"
    echo "DOMAIN=$1"
    echo "QAFORGE_SECRET_KEY=$(openssl rand -hex 48)"
    echo "QAFORGE_BOOTSTRAP_TOKEN=$(openssl rand -hex 24)"
  } | ssh azureuser@$1 'umask 077; cat > ~/qaforge/deploy/.env' && echo "$1 is configured"
}
make_env $PROD_HOST qaforge-prod
make_env $STG_HOST  qaforge-test
```

You should see: `... is configured` twice.

Do not start anything on the VMs. That is the pipeline's job.

---

## Part 5. Let GitHub into Azure

No Azure password is stored in GitHub. GitHub proves who it is with a short-lived token (OIDC). There are two identities, so the job that runs evals can never touch your servers.

### 5a. The identity that deploys
```bash
DEPLOY_APP=$(az ad app create --display-name qaforge-deploy --query appId -o tsv)
az ad sp create --id $DEPLOY_APP -o none
DEPLOY_SP=$(az ad sp show --id $DEPLOY_APP --query id -o tsv)

for S in "ref:refs/heads/main" "environment:staging" "environment:production"; do
  az ad app federated-credential create --id $DEPLOY_APP -o none --parameters "{
    \"name\": \"gh-$(echo $S | tr ':/' '--')\",
    \"issuer\": \"https://token.actions.githubusercontent.com\",
    \"subject\": \"repo:$GH:$S\",
    \"audiences\": [\"api://AzureADTokenExchange\"]}"
done

az role assignment create --assignee-object-id $DEPLOY_SP --assignee-principal-type ServicePrincipal \
  --role AcrPush --scope $(az acr show -n $ACR --query id -o tsv) -o none
for VM in $VM_PROD $VM_STG; do
  az role assignment create --assignee-object-id $DEPLOY_SP --assignee-principal-type ServicePrincipal \
    --role "Virtual Machine Contributor" --scope $(az vm show -g $RG -n $VM --query id -o tsv) -o none
done
az ad app federated-credential list --id $DEPLOY_APP --query "[].subject" -o tsv
```

You should see: three lines starting `repo:RishithReddy9@135592795/qaforge@1489722059:`. The numbers are the IDs of the GitHub account and the repository: GitHub includes them in the subject, and Azure needs an exact match. For a different repository, run the workflow once and copy the `subject claim` line from the failed Azure login step into `GH`.

### 5b. The identity that runs evals, and its Key Vault
```bash
az keyvault create -g $RG -n $KV -l $LOC --enable-rbac-authorization true -o none
KV_ID=$(az keyvault show -n $KV --query id -o tsv)
az role assignment create --assignee-object-id $(az ad signed-in-user show --query id -o tsv) \
  --assignee-principal-type User --role "Key Vault Secrets Officer" --scope $KV_ID -o none

EVAL_APP=$(az ad app create --display-name qaforge-evals --query appId -o tsv)
az ad sp create --id $EVAL_APP -o none
EVAL_SP=$(az ad sp show --id $EVAL_APP --query id -o tsv)
az ad app federated-credential create --id $EVAL_APP -o none --parameters "{
  \"name\": \"gh-environment-evals\", \"issuer\": \"https://token.actions.githubusercontent.com\",
  \"subject\": \"repo:$GH:environment:evals\", \"audiences\": [\"api://AzureADTokenExchange\"]}"
az role assignment create --assignee-object-id $EVAL_SP --assignee-principal-type ServicePrincipal \
  --role "Key Vault Secrets User" --scope $KV_ID -o none
echo "done, now wait 2 minutes"
```

### 5c. Put the model settings in the Key Vault
Wait two minutes (Azure needs time to apply the new permissions), then:
```bash
put() { az keyvault secret set --vault-name $KV --name "$1" --value "$2" -o none </dev/null && echo "stored $1"; }
while IFS='=' read -r k v; do
  [ -n "$k" ] && [ -n "$v" ] && put "eval-$(echo $k | tr 'A-Z_' 'a-z-')" "$v"
done < ~/qaforge-keys.env
put eval-azure-search-index qaforge-test
```

You should see: eight `stored eval-...` lines. If you see `Forbidden`, wait two more minutes and run the block again. If there are fewer than eight, a value in `~/qaforge-keys.env` is empty.

**Only after you have seen all eight**, delete the temporary file:
```bash
rm ~/qaforge-keys.env
```

---

## Part 6. GitHub settings

### 6a. Variables
Print the values in Cloud Shell:
```bash
echo "AZURE_TENANT_ID        $(az account show --query tenantId -o tsv)"
echo "AZURE_SUBSCRIPTION_ID  $(az account show --query id -o tsv)"
echo "AZURE_CLIENT_ID        $(az ad app list --display-name qaforge-deploy --query '[0].appId' -o tsv)"
echo "EVALS_AZURE_CLIENT_ID  $(az ad app list --display-name qaforge-evals --query '[0].appId' -o tsv)"
echo "ACR_NAME               $ACR"
echo "KEY_VAULT_NAME         $KV"
```

On GitHub: your repository → **Settings → Secrets and variables → Actions → Variables tab → New repository variable**. Create six, one per line above (name on the left, value on the right). These are IDs and names, not passwords, so they are Variables and not Secrets.

### 6b. Environments
Your repository → **Settings → Environments → New environment**. Create three, with these exact names:

**`evals`**
- No settings. Create it and go back.

**`staging`**
- Deployment branches and tags → **Selected branches and tags** → add `main`
- Environment variables → add these three:

| Name | Value |
|---|---|
| `AZURE_RESOURCE_GROUP` | `rg-qaforge` |
| `AZURE_VM_NAME` | `vm-qaforge-staging` |
| `APP_URL` | your staging address from Part 1, starting with `https://` |

**`production`**
- **Required reviewers** → tick it, add yourself, **Save protection rules**. Leave "Prevent self-review" off, or you will not be able to approve your own release.
- Deployment branches and tags → **Selected branches and tags** → add `main`
- Environment variables → add these three:

| Name | Value |
|---|---|
| `AZURE_RESOURCE_GROUP` | `rg-qaforge` |
| `AZURE_VM_NAME` | `vm-qaforge` |
| `APP_URL` | your production address from Part 1, starting with `https://` |

> **Required reviewers is the Approve button.** Without it, the pipeline deploys to production with no pause.

---

## Part 7. Test the evals

This proves your keys, your search service and the GitHub-to-Azure login all work, before a release depends on them.

GitHub → **Actions → Evals → Run workflow** → branch `main` → **Run workflow**. It can take up to 45 minutes and uses your Foundry quota.

You should see: the run gets past **Load model settings from Key Vault** and **Build the demo data and knowledge base**, and the run summary shows a scorecard table.

- A red run **with a scorecard** means the setup works and a quality score is below its threshold in `evals/thresholds.yaml`. You can continue to Part 8. A release that changes AI code will be blocked until the score passes.
- A red run **without a scorecard** means something in the setup is wrong. Open the failed step and check [Troubleshooting](#troubleshooting).

---

## Part 8. First release

The pipeline starts when something is merged into `main`.

1. Open a pull request into `main` (any change; if you have pipeline fixes waiting on a branch, use that one).
2. Wait for **Static checks**, **Backend tests** and **Frontend build** to go green, then merge.
3. GitHub → **Actions → Release** → open the new run. It builds, then deploys to staging.
4. When staging is green, open your staging address. You should see QAForge.
5. Back in the run, click **Review deployments** → tick `production` → **Approve and deploy**.
6. When it is green, open your production address.

The first visit asks for a bootstrap token to create the admin account. Read yours in Cloud Shell (and do not share it):
```bash
source ~/qaforge-vars.sh; allow_ssh
ssh azureuser@$PROD_HOST 'grep QAFORGE_BOOTSTRAP_TOKEN ~/qaforge/deploy/.env'
```
Staging has its own: the same command with `$STG_HOST`.

Jira, Confluence and GitHub are connected afterwards, in the app, on the **Setup** page. Connect your real projects on production only.

**Keep a copy of production's `QAFORGE_SECRET_KEY`** in a password manager (same command, with `QAFORGE_SECRET_KEY` instead of `QAFORGE_BOOTSTRAP_TOKEN`). It decrypts the stored MFA secrets.

---

## Part 9. Protect main

So nothing reaches the pipeline without passing the checks.

GitHub → **Settings → Rules → Rulesets → New branch ruleset**
- Name: `main`, Enforcement status: **Active**
- Target branches → **Include default branch**
- Tick **Require a pull request before merging** (required approvals: 0 if you work alone)
- Tick **Require status checks to pass** → add `Static checks`, `Backend tests`, `Frontend build`
- Tick **Block force pushes** → **Create**

Do not add the eval check as required: it only runs when AI code changed, and GitHub treats a check that did not run as missing.

You are done. From now on: **pull request → merge → check staging → Approve.**

---

# Day to day

### Release
Merge a pull request, look at staging, click Approve. If you do not want that version in production, click **Reject**. Do one or the other: a run left waiting for approval holds up the releases behind it.

**If a release fails on evals, fix that before merging anything else.** The pipeline decides whether to run evals from the files changed in the latest push, so a later merge that touches no AI code would carry the failing change through without them.

### Roll back
If a new version does not become healthy within about three minutes, the server switches back to the previous one by itself and the run fails. If it is healthy but wrong:

GitHub → **Actions → Deploy → Run workflow** → `production` → paste the full commit SHA of the last good version (shown on its Release run) → run it → approve it.

### Change a key or setting on a server
The pipeline never changes your values in `.env`. In Cloud Shell:
```bash
source ~/qaforge-vars.sh; allow_ssh
ssh -t azureuser@$PROD_HOST 'nano ~/qaforge/deploy/.env'
```
Then apply it by re-running the current release: **Actions → Deploy → Run workflow** → `production` → the SHA that is live now. For the evals' copy of a key, set a new value for the same `eval-*` secret in the Key Vault.

### Back up production
All data is on the production VM's disk. In Cloud Shell:
```bash
source ~/qaforge-vars.sh
az snapshot create -g $RG -n qaforge-$(date +%F) -o table \
  --source $(az vm show -g $RG -n $VM_PROD --query storageProfile.osDisk.managedDisk.id -o tsv)
```
For automatic backups: portal → the VM → **Backup**.

### Save money
Stop both VMs when you are not using them (compute stops billing; disks and IPs still cost a little):
```bash
source ~/qaforge-vars.sh
for VM in $VM_PROD $VM_STG; do az vm deallocate -g $RG -n $VM; done
```
Start them again with `az vm start` in place of `az vm deallocate`. **Both must be running when you merge**, or the deploy fails.

The evals also run every night and use model tokens. To stop that: GitHub → **Actions → Evals → ⋯ → Disable workflow** (re-enable it before a release that changes AI code).

### Delete everything
This permanently deletes both servers, **including all QAForge data**, the registry and the Key Vault:
```bash
az group delete -n rg-qaforge
```

---

# Troubleshooting

| You see | Cause and fix |
|---|---|
| `AADSTS70025` or "no matching federated identity record" | The subject does not match. The error shows the subject GitHub sent. Compare it with `az ad app federated-credential list --id <client id> --query "[].subject"`. Names are case-sensitive. |
| `AuthorizationFailed` or `Forbidden` right after setup | A role assignment is still propagating. Wait five minutes and click **Re-run failed jobs**. |
| Evals: "No secrets named eval-\*" | Part 5c did not finish, or `KEY_VAULT_NAME` is wrong. `az keyvault secret list --vault-name $KV --query "[].name" -o tsv` should list eight names. |
| Evals: "Knowledge sync failed" or "Azure AI Search returned HTTP ..." | Check the search endpoint (no trailing `/`), the admin key, the embedding deployment name and that the dimensions match the model. Fix the `eval-*` secret, and the same value in each VM's `.env`. |
| Evals: every model call fails | Check `eval-azure-foundry-endpoint`, `eval-azure-foundry-api-key` and `eval-azure-deployment`. |
| Deploy: "Azure CLI missing on the VM" | Run the install block in Part 3 again. |
| Deploy: "`.env` missing" | Part 4 did not finish for that VM. |
| Deploy: "API did not become healthy" | The API's last log lines are printed above this message in the job log. |
| Smoke test: "reach the site" fails | Is the VM running? Are ports 80 and 443 open (Part 2)? Is `APP_URL` exactly the address from Part 1? The HTTPS certificate can take a few minutes on the first run: re-run the job. |
| Smoke test: "sign-in is enforced" fails | Something in the server's `.env` overrides sign-in. It must not be off. |
| Trivy fails | A package in the image has a known vulnerability with a fix available. Update the package it names, or merge the matching Dependabot pull request. |
| Trivy cannot download its database | Rate limit. Re-run the job later. |
| No **Review deployments** button | Required reviewers is not set on the `production` environment, or you are not listed (Part 6b). |
| `ssh` hangs | Your Cloud Shell IP changed. `source ~/qaforge-vars.sh` then `allow_ssh`. |

---

# Optional: nightly Foundry safety scan

`.github/workflows/foundry-safety.yml` runs Azure AI Foundry's safety evaluators and the AI Red Teaming Agent against QAForge's Ask-QA every night at 03:00 India time. It does nothing until you do this, and the pipeline does not need it.

1. Create a Foundry project in a region that supports the red-teaming agent and the risk-and-safety evaluators (check Microsoft's current list). Use demo data only.
2. In that project: **Access control (IAM) → Add role assignment** → role **Azure AI User** → assign to `qaforge-evals`.
3. Add a repository variable `AZURE_AI_PROJECT` with the project endpoint, shaped like `https://<account>.services.ai.azure.com/api/projects/<project>`.
4. Run it once: **Actions → Foundry safety → Run workflow**.

The thresholds are the `foundry.*` entries in `evals/thresholds.yaml`. To see a CI run's scores on QAForge's Evals page, download its scorecard artifact and run `python scripts/ci/import_scorecard.py scorecard.json`.
