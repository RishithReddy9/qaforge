# 10. The workflow engine, gates and approvals

Files: `backend/app/workflows/engine.py` (engine), the workflow graphs `story_to_tests.py`, `automation.py`, `publish.py`,
`failure_triage.py`, `manual_bug.py`; run context and spans in `backend/app/core/observability.py`; approval endpoints in
`backend/app/api/routes.py:328-429`. Frontend: `frontend/app/components/GatePanel.tsx`, `frontend/app/review/page.tsx`,
`frontend/app/runs/[id]/page.tsx`, `frontend/app/components/RunStepper.tsx`.

## 10.1 Why LangGraph, and how it is used

Every multi-step AI task is a **LangGraph `StateGraph`** compiled with a **SQLite checkpointer**
(`data/checkpoints.db`). The checkpoint is the run's working memory: when a graph reaches a human gate it calls LangGraph's
`interrupt()`, the state is persisted, the thread is released, and the run can wait hours or days — across server restarts —
until a person decides. The decision resumes the graph from the checkpoint.

```mermaid
stateDiagram-v2
  [*] --> running: engine.start()
  running --> waiting_approval: gate() → interrupt()
  waiting_approval --> running: POST /approvals/{id}/decide → engine.resume()
  running --> completed
  running --> failed: exception / budget / restart
  running --> cancelled: terminate()
  waiting_approval --> cancelled: terminate()
```

```python
# backend/app/workflows/engine.py:49-67
def checkpointer() -> SqliteSaver:
    global _checkpointer
    if _checkpointer is None:
        conn = sqlite3.connect(settings.checkpoint_path, check_same_thread=False)
        _checkpointer = SqliteSaver(conn)
    return _checkpointer


def register(name: str):
    def deco(fn: Callable):
        _builders[name] = fn
        return fn
    return deco


def graph(name: str):
    if name not in _graphs:
        _graphs[name] = _builders[name]().compile(checkpointer=checkpointer())
    return _graphs[name]
```

Workflows register a builder with `@register("name")` at import (which is why `main.py` imports every workflow module, and
imports `manual_bug` in `lifespan` "so its approvals can resume after a restart").

| Workflow | Module | Started by | Gates |
|---|---|---|---|
| `story_to_tests` | `story_to_tests.py` | Story page → Generate tests (`POST /api/stories/{key}/generate`) | `analysis_comment`, `clarify`, `review` |
| `automate_story` | `automation.py` | Story page → Automate (`POST /api/stories/{key}/automate`) | `automation` (four-eyes), then `publish_pr` (four-eyes) |
| `failure_triage` | `failure_triage.py` | the CI poller for each new failure, or Failures → Sort | `low_confidence`, `bug`, `quarantine`, `heal` |
| `manual_bug` | `manual_bug.py` | a tester's failed manual execution | `bug` |

`publish.py` holds the shared "publish a branch as a PR" step used by automation and healing (see
[12](12-automation-and-pull-requests.md)).

## 10.2 Starting, executing, resuming

```python
# backend/app/workflows/engine.py:109-121
def start(workflow: str, project: str, subject: str, inputs: dict, user: str = "tester", trigger: str = "manual",
          wait: bool = False) -> str:
    with session_scope() as s:
        wr = WorkflowRun(workflow=workflow, project=project, subject=subject, created_by=user, trigger=trigger)
        s.add(wr)
        s.flush()
        run_id = wr.id
    audit(user, "workflow_started", f"{workflow}:{subject}", {"trigger": trigger}, run_id=run_id)
    state = {"run_id": run_id, "project": project, **inputs}
    fut = _executor.submit(_execute, workflow, run_id, project, state, user)
```

* A `WorkflowRun` row is the public face of a run (status, current step, who started it, tokens, cost, steps, result, error).
  **`created_by` is what four-eyes compares against.**
* Runs execute on a `ThreadPoolExecutor(max_workers=4)`; a per-run lock prevents two executions of the same run at once.
* `_execute` (lines 157-199) sets a `RunContext` (run id, **project = workspace**, workflow, user, token and step budgets
  restored from the row), invokes the graph inside a `workflow:<name>` span with LangGraph `thread_id = run_id`, then records
  the outcome: `waiting_approval` if the graph has a `next` node, `completed`, `failed`, or `cancelled`; it sums the run's
  cost from its `LLMCall` rows and audits `workflow_<status>` as actor `orchestrator`.
* Because the `RunContext` carries the project, everything inside a run — MCP mapping, retrieval, spans — uses that
  workspace (CLAUDE.md rule 16).
* `recover_interrupted()` at startup fails runs left `running` (their thread died) but **leaves `waiting_approval` runs
  alone: they resume from their checkpoint**.
* `terminate(run_id)` (lines 202-234) cancels a running or waiting run, cancels its pending approvals and running agent runs,
  and marks its draft cases `cancelled`. Agents check cancellation before each model or tool call (`BaseAgent._check_cancelled`),
  so a long run stops at its next step.

## 10.3 `engine.gate()` — human-in-the-loop

```python
# backend/app/workflows/engine.py:71-94
def gate(state: dict, gate_type: str, title: str, payload: dict, tools: Optional[list[str]] = None) -> tuple[Any, str]:
    """Pause the workflow for a human decision. Idempotent across LangGraph's node re-execution on resume:
    the approval id is derived from the node's input state."""
    if is_cancelled(state["run_id"]):
        raise RunCancelled(state["run_id"])
    seq = (state.get("gate_counts") or {}).get(gate_type, 0)
    apr_id = f"apr_{state['run_id']}_{gate_type}_{seq}"
    with session_scope() as s:
        wr = s.get(WorkflowRun, state["run_id"])
        if wr and wr.status == "cancelled":
            raise RunCancelled(state["run_id"])
        if s.get(Approval, apr_id) is None:
            s.add(Approval(id=apr_id, run_id=state["run_id"], gate=gate_type, title=title,
                           payload={**payload, "tools": tools or []}))
            if wr:
                wr.status, wr.current_step = "waiting_approval", f"gate:{gate_type}"
    decision = interrupt({"approval_id": apr_id, "gate": gate_type})
    return decision, apr_id


def bump(state: dict, gate_type: str) -> dict:
    counts = dict(state.get("gate_counts") or {})
    counts[gate_type] = counts.get(gate_type, 0) + 1
    return counts
```

The key subtlety, and the reason for CLAUDE.md rule 5 ("use `engine.gate()` in a node that does no other work — nodes
re-run on resume"): **LangGraph re-executes the whole interrupted node when it resumes.** Everything before `interrupt()` runs
twice. So:

* The approval id is **deterministic** — `apr_<run>_<gate>_<seq>` from the node's *input* state — and the row is only
  inserted if absent. Re-execution finds the same approval instead of creating a second one.
* `seq` comes from `gate_counts`, which the node increments with `bump()` in its *return* value, so a gate that loops (e.g.
  `review` → "more cases" → `review`) gets `_0`, `_1`, … for each real pause.
* Expensive or side-effecting work belongs in separate nodes before the gate. Work that *depends on* the decision (for
  example posting the approved Jira comment in `comment_gate`) is placed after `interrupt()` returns, so it only runs in the
  resumed execution.
* `payload["tools"]` lists the MCP write tools this approval will authorise (e.g. `["jira.add_comment"]`). The MCP gateway
  refuses any write whose approval does not name it (see [08](08-mcp-gateway-and-servers.md)).

### Deciding: `POST /api/approvals/{id}/decide`

```python
# backend/app/api/routes.py:387-429
class Decision(BaseModel):
    status: Literal["approved", "rejected", "answered"] = "approved"     # answered: clarify gate only
    approve: bool = True
    answers: list[dict] = []            # clarify gate: [{id, answer}]
    proceed_with_assumptions: bool = False
    decisions: list[dict] = []          # review gate: [{case_key, decision: approve|edit|reject, edits, reason}]
    default: str = "pending"            # review gate: cases not listed stay pending
    more: list[str] = []
    category: Optional[str] = None      # low-confidence triage gate
    edits: dict = {}                    # bug gate edits
    title: Optional[str] = None         # publish_pr gate: the reviewer's edited pull request title and description
    body: Optional[str] = None
    comment: str = ""
    user: str = "tester"

    @model_validator(mode="after")
    def _no_mixed_signals(self):
        """A "no" in either field is a no: {"approve": false} must never be recorded as approved."""
        if not self.approve or self.status == "rejected":
            self.status, self.approve = "rejected", False
        return self
...
def decide(approval_id: str, d: Decision, request: Request) -> dict:
    ...
    authorize_gate_or_403(user, gate_name, started_by, approval_id)
    sent = d.model_fields_set
    if not sent & {"status", "approve", "decisions", "answers", "category", "proceed_with_assumptions", "more"}:
        raise HTTPException(422, "Nothing was decided. Choose approve or reject.")
```

The checks, in order:

1. **Workspace scope** — `_approval_in_scope` loads the approval and its run and calls `context.check(run.project)` (404 for
   another workspace's approval).
2. **Role and four-eyes** — `authorize_gate_or_403(user, gate, started_by)` (see [03-auth.md](03-auth.md#34-roles-and-permissions-governancerolespy)).
3. **Nothing is approved by default** — an empty body is refused; a review approval must decide at least one case; "answered"
   is only for the clarify gate; and `engine.resume` re-checks that the decision is explicit for each gate type
   (`engine.py:131-141`). A "no" in either `approve` or `status` is a no.
4. `engine.resume` marks the approval decided (status, decision, who, when), **seals** `sha256(payload + decision)`
   (`approvals.seal`), audits `gate_decided`, and resumes the graph with `Command(resume={...decision, "decided_by": user})`.

A person who may not decide (e.g. a tester on a code gate) uses `POST /api/approvals/{id}/request-approval` instead: it
records `{by, at, note}` in the payload and audits `approval_requested`; leads see it in their review queue. Nothing is
changed in any outside system. `GET /api/approvals` lists the current workspace's approvals decorated with `can_decide` and
the reason, so the frontend shows either the decision buttons or the request button.

## 10.4 Run context, budgets and traces

```python
# backend/app/core/observability.py:69-78
@dataclass
class RunContext:
    run_id: str
    project: str
    workflow: str = ""
    user: str = "system"
    tokens_used: int = 0
    steps: int = 0
    token_budget: int = field(default_factory=lambda: settings.run_token_budget)
    step_budget: int = field(default_factory=lambda: settings.run_step_budget)
```

`current_run` is a contextvar. The LLM gateway adds tokens to it and refuses calls past `token_budget`; `BaseAgent.agent_run`
counts steps and refuses past `step_budget`. Every `span()` inside a run gets `run_id` and its parent span, which produces the
trace tree a run page shows (`GET /api/runs/{id}/trace`):

```
workflow:story_to_tests
 ├─ agent:requirements_analyst:analyse
 │   ├─ tool  jira.get_issue
 │   ├─ retrieval retrieve
 │   └─ llm:reasoning
 ├─ agent:requirements_analyst:clarify → llm:fast (question_resolver)
 ├─ agent:test_designer:conditions → llm:reasoning
 ├─ agent:test_designer:cases → llm:reasoning
 ├─ agent:critic:loop0 → llm:reasoning
 └─ ...
```

## 10.5 Run endpoints

| Endpoint | Purpose |
|---|---|
| `GET /api/runs` | recent runs of the current workspace |
| `GET /api/runs/{id}` | one run: status, step, result, approvals, cases, scripts (workspace-checked) |
| `GET /api/runs/{id}/trace` | span tree |
| `POST /api/runs/{id}/terminate`, `POST /api/runs/terminate-all` | cancel |
| `GET /api/approvals[?status=]`, `GET /api/approvals/{id}` | approvals (review approvals include cases and datasets) |
| `POST /api/approvals/{id}/decide`, `/request-approval` | decide or ask someone who may |

Testers never see run ids, tiers, tokens or agent names on their screens (CLAUDE.md: "Screens use plain words"); the run page
shows a step-by-step story path (`RunStepper.tsx`, `StoryPath.tsx`) and admins see the technical trace under AI oversight.
