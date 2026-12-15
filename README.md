# QAForge — an AI assistant for software testers

QAForge reads Jira stories, asks the product owner what is unclear, writes test cases and test data, drafts automation, sorts CI
failures and drafts bug reports. A person approves everything that writes to Jira or GitHub (rerunning a CI job is the one
exception). Testers and leads do all their work in the web page.

It works with Jira and Confluence Cloud, GitHub and GitHub Actions.

## Quick start
Needs Python 3.12+, Node.js 20+, git, and a key for at least one model provider. There is no mock mode.

```bash
python -m venv .venv            # then activate it
pip install -r backend/requirements.txt
python scripts/dev.py setup     # creates .env; add your model keys to it
python scripts/dev.py models    # checks the models
python scripts/dev.py dev       # web: http://localhost:3000
```

The first visit creates the admin. The web page then guides you through connecting Jira and GitHub.

## Documentation
| For | Read |
|---|---|
| Testers and leads | [docs/TESTER_GUIDE.md](docs/TESTER_GUIDE.md) |
| Admins | [docs/ADMIN_SETUP.md](docs/ADMIN_SETUP.md) |
| How it is built | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| Azure deployment and pipeline | [docs/AZURE_DEPLOYMENT.md](docs/AZURE_DEPLOYMENT.md), [docs/PIPELINE_SETUP.md](docs/PIPELINE_SETUP.md) |
| Optional Azure guardrails and DeepEval | [docs/AZURE_GUARDRAILS.md](docs/AZURE_GUARDRAILS.md), [docs/AZURE_AND_DEEPEVAL.md](docs/AZURE_AND_DEEPEVAL.md) |
| Fewer questions for the product owner | [docs/PROJECT_CONTEXT.md](docs/PROJECT_CONTEXT.md) |

## Development
```bash
python scripts/dev.py test      # backend tests (offline, test-only fake model)
python scripts/dev.py evals     # eval scorecard (needs real model keys)
cd frontend && npm run build
```

## Data handling
Production uses Microsoft Presidio for English PII detection, Azure Prompt Shields for prompt and document screening, and NeMo
Guardrails for contextual input and output checks. The optional Azure Language integration extends PII coverage. Review the
recognizer coverage for your workspace's languages and data. Managed safety pauses model work when a required check cannot run.
Set `ALLOW_EXTERNAL_FALLBACK=false` to keep QAForge model traffic on approved internal providers. See the
[implementation plan](docs/IMPLEMENTATION_PLAN.md) for safety, Langfuse and online evaluation setup.

### Azure knowledge search

Configure Azure AI Search and an Azure OpenAI embedding deployment before syncing workspace knowledge. See the [Azure AI Search setup](docs/ADMIN_SETUP.md#azure-ai-search-for-workspace-knowledge).
