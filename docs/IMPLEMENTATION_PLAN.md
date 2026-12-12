# QAForge implementation plan

## Safety and governance

- Use Microsoft Presidio to redact user and project content before it reaches any provider. Evaluate recognizer coverage for the languages and identifiers the workspace uses. Keep schema validation, workspace authorization, tool permissions, approval checks and execution isolation at their enforcement boundaries.
- Send sanitized user prompts and untrusted documents to Azure Prompt Shields as separate inputs. Use NVIDIA NeMo Guardrails for contextual policy on agent inputs and outputs. Block or hold for review when a required safety service is unavailable. Treat the old regex decisions as development fixtures during migration and remove production reliance on them.
- Add versioned migrations, encryption for stored connector credentials, workspace-scoped external identifiers, and one-time approvals bound to exact connector arguments. Tighten admin and tester access and attach evaluated artifact versions to governance decisions.

## Evaluations, observability and reporting

- **Offline evals** show DeepEval runs and case results for versioned synthetic fixtures. Cover at least 100 agentic cases across three domains before adding the RAG suite. Score the actions and evidence from actual workflow replay, including tool order, approval boundaries, failures, budgets, recovery, and user-visible outcomes. Add RAG retrieval, citations, faithfulness, stale evidence and abstention cases. Keep judge controls and mark uncalibrated thresholds provisional.
- **Online evals** show actual Ask and workflow interactions, user feedback, and sampled quality scores. Report traffic, the sample denominator, pending and failed evaluations, and deployment versions. Use consent and retention settings before capturing content for judging. Keep raw customer content out of telemetry exports by default.
- Send OpenTelemetry trace metadata to Langfuse and link scores, guardrail decisions, model and embedding calls, tool outcomes, cost, and processing versus approval time. Add live connector checks, job freshness, alerts and downloadable reports. Preserve distinctions between offline eval findings, observed production signals and human release decisions.

## Workflow and UI gaps

- Complete web model setup, separate app and test repositories, and verified CI dispatch and JUnit readiness. Require source confirmation, make Jira questions editable, map replies to questions, and flag affected cases when their sources change.
- Add isolated functional test execution with no secrets and network access limited to the app under test. Tie automation to a passing CI result for the merged revision, limit environment reruns to one, and link automated and manual retests to Jira bugs that reach the Done category.
- Refresh PR evidence on new CI results. Put coverage, test results, open bugs, untested areas and risks together for an explicit release decision. Finish responsive, keyboard and status-color details.

## Final verification

Run the backend suite, synthetic eval replay, frontend build and browser checks after implementation. Update stale tests for intentionally removed features and add focused regression coverage where the existing tests do not cover the required behavior. Verify live integrations and evals on a designated non-demo project with test writes authorized for Jira and GitHub.

## First implementation pass

- Managed safety requires Presidio, Azure Prompt Shields and the NeMo policy model when `GOV_ENVIRONMENT=production` or `QAFORGE_REQUIRE_MANAGED_SAFETY=true`. For local installation use `backend/requirements-safety.txt` and install the English `en_core_web_lg` model. `CONTENT_SAFETY_ENDPOINT` and `CONTENT_SAFETY_KEY` configure Prompt Shields. `NEMO_POLICY_BASE_URL`, `NEMO_POLICY_MODEL` and `NEMO_POLICY_API_KEY` configure the approved NeMo policy model. Managed voice reports require typed input until pre-transcription redaction is available.
- Set `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` to export metadata through OTLP. Workspace settings default online judge sampling to zero. An admin can opt in with a percentage for cited Ask answers. Scores cover answer relevancy. Workflow counts and draft decisions are observed signals. The live judge uses the internal provider policy and the evaluation store keeps scores and feedback rather than raw prompts.
- `evals/golden/workflow_contracts.json` has 108 agentic scenarios and 24 RAG scenarios across parcel delivery, library holds and venue reservations. `evals/score_contracts.py` scores observed replay actions and citations, counts missing observations as failures, and rejects duplicate observations. The replay adapter still needs to produce observations from QAForge for all cases. The current DeepEval run remains separately visible in Offline evals.
- Saved Jira and GitHub credentials use encrypted storage. The app rewrites a legacy plaintext connection file atomically when loading it. Preserve the existing `QAFORGE_SECRET_KEY` or `data/secret.key` with the database and connection settings so the ciphertext remains readable.
