# QAForge — Agentic AI platform for software testers

QAForge takes the repetitive work out of a tester's day. AI agents read Jira stories, ask the right questions, design
test cases and test data, write automation, sort CI failures, draft bug reports and fix broken locators. A person
approves every change to an outside system.

| If you are | Read |
|---|---|
| A tester or lead using it | [Tester guide](docs/TESTER_GUIDE.md) |
| Installing or running it | [Admin setup](docs/ADMIN_SETUP.md) |
| Changing the code | [Architecture](docs/ARCHITECTURE.md) |

## Run it locally

You need Python 3.12+, Node.js 20+, git, a Jira Cloud site, a GitHub repository (free accounts work) and at least one
model key.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
python scripts/dev.py setup      # first time: creates .env, installs everything
```

Put your model key in `.env`, for example:

```ini
GENAILAB_BASE_URL=<your OpenAI-compatible base URL>
GENAILAB_API_KEY=<your key>
```

Then check the models and start:

```bash
python scripts/dev.py models
python scripts/dev.py dev        # web http://localhost:3000, API http://localhost:8000
```

Create the first admin in the browser, then follow [Admin setup](docs/ADMIN_SETUP.md) to connect Jira and GitHub.
There is no offline or mock mode: QAForge needs a real model.

## Commands

```bash
python scripts/dev.py test            # backend tests (offline, with a test-only fake model)
python scripts/dev.py evals           # eval scorecard on real models
python scripts/dev.py check           # compile, tests and the eval gate
python scripts/dev.py connect-check   # test the Jira, Confluence and GitHub connections
python scripts/dev.py reset           # wipe local data
python scripts/dev.py seed-real       # load the sample scenario into throw-away accounts
```

Frontend: `cd frontend && npm run build`.

## Your data

- Emails, card and ID numbers, phone numbers, keys, tokens and passwords are redacted before any model call. Names and
  addresses are redacted only when Azure AI Language is configured. Audio sent for transcription is not redacted.
- External fallback providers (Groq, Gemini) are off unless `ALLOW_EXTERNAL_FALLBACK=true`, and never used for a
  workspace set to internal providers only.
- Prompt-injection detection catches known phrasings only. A person approving every outside write is the real control.

## Code layout

| Folder | |
|---|---|
| `backend/` | FastAPI, LangGraph workflows, agents, guardrails, governance |
| `frontend/` | Next.js web app |
| `mcp-servers/` | The tools that talk to Jira, Confluence, GitHub and git |
| `evals/` | Golden sets, pass marks and the eval runner |
| `deploy/`, `.github/workflows/` | Docker Compose for one Azure VM, and the pipeline |
| `sample-app/`, `seed/` | Optional demo material; the product never reads it by default |

## Troubleshooting

| Symptom | Fix |
|---|---|
| Certificate errors | `pip install truststore`, or point `GENAILAB_CA_BUNDLE` / `REAL_TOOLS_CA_BUNDLE` at your company's CA file. Do not turn off certificate checking |
| 401/403 from a model | Check the key and the base URL |
| A model id is rejected | `python scripts/dev.py models` lists what your provider offers; edit `backend/app/llm/models.yaml` |
| "Can't reach the QAForge API" | Start `dev.py dev`; the API listens on port 8000 |
| Port already in use | Change `QAFORGE_API_PORT` in `.env` |

More: [deployment](docs/AZURE_DEPLOYMENT.md) · [pipeline](docs/PIPELINE_SETUP.md) ·
[safety and governance](docs/PRODUCTION_READINESS.md) · [Azure guardrails](docs/AZURE_GUARDRAILS.md) ·
[Azure AI Foundry and DeepEval](docs/AZURE_AND_DEEPEVAL.md) · [design](docs/QAForge_Solution_Design.pdf)
