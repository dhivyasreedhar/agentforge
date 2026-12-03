# Agent Reasoning & Execution Engine

A standalone, provider-independent agent orchestration engine — integrates the tool
execution framework's registry/executor and the model inference gateway, but
depends on neither's concrete classes (see "Layering" below).

## Models

`core/models.py`: `AgentTask` (a submitted goal + strategy + budget + model_id),
`ExecutionPlan` (a DAG: `steps: list[PlanStep]` + `dependencies: list[StepDependency]`,
edges kept separate from nodes so cycle detection and dependency-existence checks are
first-class, independently-validatable operations), `AgentState` (the full checkpointed
snapshot — plan, budget, evidence, step results, enough of the original `AgentTask` to
reconstruct it for a resume), `ExecutionEvent` (structured, with a mandatory concise
`summary` — never raw model chain-of-thought), `EvidenceReference` (provenance back to
the step that produced it), `ExecutionResult` (the final report, with `gaps` for any
failed/skipped step — never silently dropped).

## Strategies

Three interchangeable implementations of one `ExecutionStrategy` protocol
(`agents/runtime.py`), selected per `AgentTask.strategy`:

- **`react`** (`agents/strategies/react.py`) — a single interleaved loop of
  model-driven tool selection (native tool-calling) and execution. Each turn appends
  one more `PlanStep` to the plan, so the run is checkpointed the same way every other
  strategy is.
- **`plan_and_execute`** (`agents/strategies/plan_and_execute.py`) — plan once via the
  structured planner, execute the whole DAG (independent steps within one topological
  level run concurrently via `asyncio.gather`), with exactly one bounded replan pass if
  a step fails.
- **`planner_executor_verifier`** (`agents/strategies/planner_executor_verifier.py`) —
  plan, execute (reuses `plan_and_execute`'s DAG execution directly), then ask a
  `Verifier` whether the evidence is sufficient; if not, replan and go again, bounded by
  `AgentTask.max_replan_rounds`.

## The `$ref` grounding convention

A `PlanStep.tool_arguments` value may be a literal, or an explicit
`{"$ref": "step:<step_id>.output.<path>"}` marker naming a prior step's real recorded
output (`agents/grounding.py`). This is the same anti-fabrication posture the tool
execution framework's tool `$ref`s take: a literal value is never reinterpreted as a
reference, however
plausible it looks, and a `$ref` that doesn't resolve to a real, already-recorded step
output raises `GroundingViolationError` rather than silently falling through.

## Planning and verification

`agents/planner.py`'s `StructuredPlanner` uses a `ModelProvider`'s structured-output
mode to produce/revise a validated `ExecutionPlan`. It is told exactly which real
tools exist (via `ToolCatalog`); a step naming any other tool is rejected
(`PlanningError`), and the plan is validated for cycles/dependency-existence
(`agents/scheduler.py`) before it's ever scheduled. `agents/verifier.py`'s
`StructuredVerifier` asks the model whether accumulated evidence satisfies the goal,
returning `(sufficient, confidence, summary)`.

## Budgets, checkpointing, cancellation, approval

- **Budgets** (`agents/budget.py`): fixed-policy enforcement across steps/tokens/
  dollars/seconds — deliberately the simple mechanism every strategy actually uses, not
  the adaptive budget-allocation research contribution.
- **Checkpointing** (`agents/checkpoint.py`): `ARCHITECTURE.md` Section 6's dual
  design — append-only `agent_execution_events` + a materialized `agent_task_state`
  snapshot. `InMemoryCheckpointStore` (process-local only — explicitly not a real
  resumability guarantee) and `PostgresCheckpointStore` (real, verified live).
- **Cancellation**: cooperative, checked between DAG scheduling levels, not mid-tool-
  call.
- **Approval**: a write-action tool call that needs human approval fails with
  `error.code == "approval_required"` (the tool execution framework's existing
  `ApprovalPolicy` — not reinvented); the orchestrator transitions the task to `awaiting_approval` and
  checkpoints; `agent approve <task_id>` re-submits the same invocation
  `pre_approved=True`.

## Layering

`agents` depends only on `core.protocols`, never on `tools`'/`models`'/`memory`'s
concrete classes. `ToolCatalog`/`ToolExecutorProtocol`/`MemoryWriter` are structurally
shaped to match the real `ToolRegistry`/`ToolExecutor`/`MemoryManager` exactly, so
those real classes satisfy them with zero adapter code. The one documented exception is
`agents/sdk.py` — the composition root that wires a real end-to-end caller, mirroring
`cli.py`'s role at the top level.

## Memory integration, kept minimal

`AgentDependencies.memory: MemoryWriter | None` is additive — `None` changes nothing.
When set, `AgentOrchestrator` writes one episodic summary when a task reaches a
terminal status. No strategy was rewired to read/write memory itself, matching memory's
own "independent of specific agent strategies" design goal.

## CLI and SDK

```bash
uv run agentforge agent run --goal "..." --strategy react --model-id llama3.2:3b
uv run agentforge agent run-workflow docs-investigation --question "..." --model-id llama3.2:3b
uv run agentforge agent run-workflow github-issue --owner ... --repo ... --issue-number N --model-id llama3.2:3b
uv run agentforge agent run-workflow multi-source-qa --question "..." --model-id llama3.2:3b
uv run agentforge agent status <task_id>
uv run agentforge agent events <task_id>
uv run agentforge agent resume <task_id>
uv run agentforge agent cancel <task_id>
uv run agentforge agent approve <task_id>
```

`agents/sdk.py` exposes the same operations as plain async functions
(`run_agent_task`, `resume_agent_task`, `approve_step`, `cancel_agent_task`,
`get_task_status`, `get_task_events`) for direct Python use.

## Adding a fourth strategy or workflow

A new strategy implements `ExecutionStrategy`'s `run(task, state, deps) -> AgentState`
and is added to `agents/orchestrator.py`'s `_STRATEGIES` dict — the orchestrator never
needs to change. A new reference workflow is a new builder function in
`agents/workflows.py` returning an `AgentTask`; no other module needs to change.

## Honesty: what was and wasn't verified live

- `PostgresCheckpointStore` verified live against the real compose Postgres: save/load
  state, append/list events, missing-task-id handling, and a real finding (`asyncpg`
  returns a `jsonb` column as a plain string, no custom codec needed).
- `agentforge agent run`/`run-workflow` executed for real end to end against real local
  infra (Postgres checkpointing, Qdrant-backed `knowledge_retrieval`, local Ollama
  `llama3.2:3b`): the run reaches a clean terminal status with real budget accounting,
  no crashes.
- **A real, reproducible local-model limitation**, found via that live testing:
  `llama3.2:3b` did not reliably call tools via either `react`'s native tool-calling
  (two separate live attempts both completed with the model answering conversationally
  instead of invoking `knowledge_retrieval`) or the structured planner's `tool_name`
  field (observed omitting it, or nesting it inside `tool_arguments`, across repeated
  calls with the same prompt). This is the same class of finding
  `docs/MODEL_COMPARISON.md` already documented for this model's tool-calling
  reliability, reconfirmed at the full-agent-loop level — the engine's own logic is not
  at fault: `PlanningError` correctly rejected the model's ungrounded plans rather than
  guessing a tool name. One real, narrow bug *was* found and fixed from this: the
  planner now tolerates `tool_name` nested inside `tool_arguments` (still validated
  against the real tool catalog, never trusted blindly).
- **Not verified live this session**: the GitHub-issue reference workflow. Only
  `plan_and_execute`'s strategy-level control flow has dedicated unit tests;
  `react.py`, `planner_executor_verifier.py`, `orchestrator.py`, `workflows.py`,
  `sdk.py`, and the CLI's `agent` subcommands have no dedicated unit tests of their own
  (the lower-level modules they all depend on — planner, scheduler, grounding, budget,
  checkpoint — are unit-tested).
