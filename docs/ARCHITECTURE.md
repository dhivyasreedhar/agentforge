# AgentForge Architecture

This document describes the target architecture; most subsystems below are now
implemented for real (see `README.md` for current status and `docs/ROADMAP.md` for
build history and dependency order). Where a decision is genuinely open (e.g. the
OTel Demo's log backend), that is stated explicitly rather than asserted as fact.
Where the original design sketch in this document was superseded by the real
implementation, Section 2 says so explicitly rather than leaving the sketch looking
current.

AgentForge is a model-agnostic framework for building, running, and evaluating autonomous
LLM agents. Its reference application is autonomous engineering-incident investigation
against the [OpenTelemetry Demo](https://github.com/open-telemetry/opentelemetry-demo), a
realistic multi-service e-commerce app instrumented with traces, metrics, and logs, with a
built-in feature-flag service for injecting faults. See `DATA_SOURCES.md` for exactly what
data this pulls from the demo, and `RESEARCH_PLAN.md` for the project's original research
contribution — adaptive, budget-aware agent execution.

## 1. System architecture and data flow

The system is organized around twelve subsystems with explicit, narrow boundaries. Each
owns one responsibility and talks to its neighbors through typed interfaces (Section 2),
not shared mutable state.

```mermaid
flowchart TB
    subgraph Client
        DASH[Dashboard - Next.js]
        API[API Layer - FastAPI]
    end

    subgraph Reasoning
        ORCH[Orchestration Engine]
        PLAN[Planner - DAG build and replan]
        BUDGET[Budget Controller]
    end

    subgraph Execution
        TOOLS[Tool Registry and Execution]
        GATEWAY[Model Gateway]
    end

    subgraph Knowledge
        RETRIEVAL[Hybrid Retrieval]
        MEMORY[Memory - episodic and semantic]
        INGEST[Ingestion and Indexing]
    end

    subgraph Storage
        PG[(PostgreSQL)]
        QD[(Qdrant)]
        RD[(Redis)]
    end

    subgraph Observability
        OBS[Observability and Eventing]
    end

    subgraph ReferenceApp["Reference app: OpenTelemetry Demo"]
        OTEL[Traces / Metrics / Logs / Source / Feature flags]
    end

    subgraph Eval
        EVALH[Evaluation Harness]
    end

    DASH --> API
    API --> ORCH
    ORCH --> PLAN
    ORCH --> BUDGET
    ORCH --> TOOLS
    ORCH --> MEMORY
    PLAN --> MEMORY
    BUDGET --> GATEWAY
    BUDGET --> RETRIEVAL
    TOOLS --> OTEL
    TOOLS --> GATEWAY
    RETRIEVAL --> QD
    RETRIEVAL --> PG
    MEMORY --> PG
    MEMORY --> QD
    MEMORY --> RD
    INGEST --> OTEL
    INGEST --> QD
    INGEST --> PG
    ORCH --> OBS
    OBS --> RD
    ORCH --> PG
    EVALH --> ORCH
    EVALH --> PG
    EVALH --> OTEL
```

**Subsystem responsibilities:**

| Subsystem | Owns | Does **not** own |
|---|---|---|
| Dashboard | Browser UI for driving/observing runs: playground, live execution-graph view, tool/knowledge-base/retrieval/memory explorers, benchmark & cost views | Any business logic — purely a client of the API Layer's `/v1/*` surface, same contract a CLI or any other caller would use |
| API Layer | HTTP surface: submit/inspect runs, stream progress, manage eval runs | Any business logic |
| Orchestration Engine | Drives the DAG, owns checkpointing, retries, run lifecycle | Deciding *what* to do next (that's the Planner) |
| Planner | Builds/revises the investigation DAG from a goal + accumulated evidence | Executing anything |
| Budget Controller | Allocates/reallocates token/$/time budget across steps; picks model tier and retrieval depth under budget pressure | Making the investigation's substantive decisions |
| Tool Registry & Execution | Typed tool discovery + sandboxed async execution against the reference app | Reasoning about results |
| Model Gateway | Uniform request/response contract across frontier + open-weight providers; tracks cost/latency/tokens on every call | Prompt construction / reasoning strategy |
| Hybrid Retrieval | Dense + lexical search, reranking, multi-hop query decomposition | Storing documents (that's Ingestion) |
| Memory | Episodic (per-run transcript) + semantic (distilled facts) + session scratchpad | Retrieval of arbitrary ingested documents |
| Ingestion & Indexing | Pulls source/docs/traces/metrics/logs from the reference app, chunks, embeds, writes to storage | Querying at investigation time |
| Observability | Structured execution events, real-time streaming, self-instrumentation via OpenTelemetry | Business state (that's Postgres via Orchestration) |
| Evaluation Harness | Runs golden incidents, scores accuracy/cost/latency, tracks regressions | Defining what "correct" means for a one-off investigation (that's left to the golden-scenario's recorded ground truth) |

Data flow is described in full, with diagrams, in `DATA_FLOW.md`. In summary: an
**ingestion flow** (offline/on-demand, reference app → Ingestion → Qdrant + Postgres) feeds
a **investigation flow** (online, API → Orchestration → {Planner, Budget Controller,
Tools, Retrieval, Model Gateway, Memory} in a loop → persisted report), with Observability
and the Evaluation Harness as cross-cutting concerns over both.

## 2. Core domain models and typed interfaces

All interfaces are `typing.Protocol` (structural typing), not abstract base classes — this
is a deliberate choice (see `adr/0001-architecture.md`): anything that matches the shape is
a valid implementation, so a new model provider or tool never has to inherit from an
AgentForge base class. All value objects are Pydantic models for validation at every
boundary. Everything that crosses an I/O boundary is `async`.

**Shared value objects** (illustrative shape, not final field lists):

```python
class TokenUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int


class CostEstimate(BaseModel):
    amount_usd: Decimal
    model_id: str


class Budget(BaseModel):
    total_tokens: int
    total_usd: Decimal
    total_seconds: float
    spent_tokens: int = 0
    spent_usd: Decimal = Decimal(0)
    spent_seconds: float = 0.0
    # invariant: spent_* never exceeds total_* — enforced by BudgetController,
    # checked by property-based tests (see Section 9)


class RetrievedChunk(BaseModel):
    chunk_id: str
    source: str  # e.g. "otel-demo/src/cartservice", "trace:<trace_id>"
    text: str
    dense_score: float | None
    lexical_score: float | None
    rerank_score: float | None


class ToolResult(BaseModel):
    tool_name: str
    ok: bool
    output: dict[str, Any]
    error: str | None


class PlanNode(BaseModel):
    node_id: str
    goal: str
    depends_on: list[str]
    status: Literal["pending", "running", "done", "failed", "skipped"]


class Plan(BaseModel):
    nodes: list[PlanNode]  # a DAG: edges are each node's depends_on


class InvestigationRun(BaseModel):
    run_id: str
    status: Literal["running", "done", "failed", "budget_exhausted"]
    plan: Plan
    budget: Budget
    created_at: datetime
```

**Core protocols** (signatures illustrative):

```python
class ModelProvider(Protocol):
    async def complete(self, request: CompletionRequest) -> CompletionResponse: ...

    # CompletionResponse carries TokenUsage + CostEstimate + latency on every call —
    # non-negotiable from day one, because the Budget Controller and the adaptive
    # budget-aware execution research contribution both depend on this data existing
    # for *every* call, not bolted on retroactively.


class Tool(Protocol):
    name: str
    description: str
    input_schema: type[BaseModel]

    async def execute(self, input: BaseModel) -> ToolResult: ...


class Retriever(Protocol):
    async def retrieve(self, query: str, k: int) -> list[RetrievedChunk]: ...


class Reranker(Protocol):
    async def rerank(self, query: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]: ...


class MemoryStore(Protocol):
    async def append_episodic(self, run_id: str, event: dict[str, Any]) -> None: ...
    async def write_semantic(self, fact: SemanticFact) -> None: ...
    async def query_semantic(self, query: str, k: int) -> list[SemanticFact]: ...


class Planner(Protocol):
    async def plan(self, goal: str, evidence: list[RetrievedChunk]) -> Plan: ...
    async def replan(self, plan: Plan, new_evidence: list[RetrievedChunk]) -> Plan: ...


class BudgetController(Protocol):
    async def allocate(self, run: InvestigationRun, node: PlanNode) -> StepBudget: ...
    async def record_spend(
        self, run_id: str, node_id: str, usage: TokenUsage, cost: CostEstimate, seconds: float
    ) -> None: ...


class EvaluationMetric(Protocol):
    def score(self, run: InvestigationRun, ground_truth: GoldenScenario) -> MetricResult: ...
```

**Superseded by the real implementation**: this section is the original design
sketch, kept here as historical illustration rather than rewritten to track every
later model exactly (it was already explicitly "illustrative, not final" before any
of this existed). `Plan`/`PlanNode`/`InvestigationRun` were replaced outright by
`ExecutionPlan`/`PlanStep`/`StepDependency`/`AgentTask`/`AgentState` in the real
agent engine (DAG dependencies are now a first-class, separately-validatable edge
list, not a per-node `depends_on` field); `SemanticFact` and the sketch
`MemoryStore` above were replaced by one uniform `MemoryRecord`/`MemoryQuery` shape
and a generic CRUD+query `MemoryStore` in the real memory subsystem, covering all
five memory kinds (working/session/episodic/semantic/procedural), not just
episodic+semantic. `BudgetController` above shows only its original two methods
(`allocate`/`record_spend`); the real adaptive-budget-aware-execution Protocol adds
`should_verify`/`should_stop`, and `allocate` itself takes `(task, state, step)` —
the live `AgentState`, not just the sketch's `run`/`node` — since the heuristic and
learned policies (`agentforge.evaluation.policies`) need evidence/failure state from
the in-progress run to route, not just the static original task;
`EvaluationMetric.score` above also predates the real evaluation harness's
`ScoringContext` parameter. The real, current shape of every model and protocol
lives in `src/agentforge/core/{models, protocols}.py` — read those directly rather
than this sketch for anything that must be accurate today.

**Exception hierarchy** (see also Section 7):

```
AgentForgeError
├── ModelProviderError
│   ├── RateLimitError
│   └── ContextLengthExceededError
├── ToolExecutionError
│   └── ToolTimeoutError
├── RetrievalError
├── PlanningError
├── BudgetExhaustedError
└── PersistenceError
```

## 3. Package and repository structure

Actual layout, as created by the original code scaffold (amended here from the
original draft tree to match what was actually built — see `docs/progress-log.md`'s
first entry for the reconciliation):

```
agentforge/
├── src/agentforge/
│   ├── core/              # value objects, protocols, exceptions, config, logging, health — implemented
│   ├── agents/            # planning (DAG build/replan), orchestration (DAG execution,
│   │                      #   checkpointing), budget control, three execution
│   │                      #   strategies — implemented
│   ├── ingestion/         # loaders, chunkers, embedders
│   ├── retrieval/         # dense + lexical search, reranker, multi-hop orchestration
│   ├── memory/            # working/session/episodic/semantic/procedural memory,
│   │                      #   write-policy gating, scoring/dedup/expiration, the
│   │                      #   multi-source context assembler — implemented
│   ├── tools/             # typed tool registration/discovery (the Tool protocol's home)
│   ├── integrations/      # concrete tool adapters, incl. integrations/otel_demo/:
│   │                      #   real Jaeger/Prometheus/OpenSearch query tools,
│   │                      #   similar-incidents/incident-report tools — implemented
│   │                      #   (fault injection itself lives in scenarios/, below,
│   │                      #   never registered as a tool the agent can call)
│   ├── scenarios/         # fault-injection harness + golden scenarios (GoldenScenario,
│   │                      #   FaultInjector, run_scenario) — implemented, depends
│   │                      #   only on core; scenarios/harness.py is a composition-
│   │                      #   root exception shared by cli.py and api/v1/benchmarks.py
│   ├── models/            # Model Gateway + provider adapters (frontier, open-weight)
│   ├── observability/     # structured events, OTel self-instrumentation, streaming
│   ├── evaluation/        # scoring/regression tracking over the OTel Demo
│   │                      #   application's golden scenarios — implemented;
│   │                      #   evaluation/policies/ — real BudgetController
│   │                      #   implementations (fixed/heuristic/learned) — implemented
│   └── api/               # FastAPI app; api/v1/* is a versioned,
│                          #   API-key-authenticated composition-root exception
│                          #   backing the dashboard — see Section 3
├── tests/                  # mirrors src/agentforge/*
├── docs/
├── configs/                # non-Python config data (prompt templates, eval scenarios) — empty until needed
├── data/                   # local data: ingestion fixtures, OTel Demo fault-injection
│                           #   experiment logs (data/incidents/) — gitignored contents
├── experiments/            # adaptive budget-aware execution research experiment
│                           #   scripts/outputs — gitignored contents
├── .otel-demo/             # pinned upstream OTel Demo checkout (scripts/otel_demo.sh),
│                           #   gitignored, never vendored into this repo's history
└── scripts/                # one-off developer utility scripts (incl. otel_demo.sh)
```

Every subpackage other than `core` may depend on `core`; subpackages do not depend on each
other directly except through the interfaces `core` defines (e.g. `agents` depends on the
`Planner`/`BudgetController`/`Tool`/`ModelProvider` *protocols* from `core`, never on
`tools`' or `models`' concrete classes). This is what "favor modular abstractions over
framework lock-in" means structurally: swapping a concrete planner or model provider never
requires touching the orchestration logic in `agents`.

This rule has two named categories of exception, both narrow and deliberate, never
silent:

1. **Structural-shape protocols copying a real class exactly**: `core.protocols.
   ToolCatalog`/`ToolExecutorProtocol` are shaped to match `agentforge.tools.
   registry.ToolRegistry`/`tools.executor.ToolExecutor` exactly, and `MemoryWriter`
   matches `agentforge.memory.manager.MemoryManager.write_episodic_summary`
   exactly — in each case the real class satisfies the protocol structurally with zero
   adapter code and zero import from `agents` back into `tools`/`memory`.
2. **Generic, non-identity-bearing utility reuse**: a handful of plain, swappable-in-
   principle utilities are imported directly across packages rather than reimplemented,
   because reimplementing them would be pure duplication with no abstraction benefit —
   `retrieval.context_assembler` imports `ingestion.chunking.tokenizer.count_tokens` and
   `ingestion.embedding.cache.EmbeddingCache`; `memory` imports that same `count_tokens`
   (for its own, more general multi-source context assembler) and `ingestion.embedding.
   providers.LocalDenseEmbeddingProvider`/`get_qdrant_client`/`get_async_qdrant_client`
   (the plain client-builder functions, not any chunk-collection-specific schema). What
   is **not** in this category: `memory` defines its own Qdrant collection schema
   (`memory/qdrant_schema.py`, collection `agentforge_memory`) independently rather than
   importing `ingestion.embedding.qdrant_schema`'s `agentforge_chunks` identity — a
   different collection is a different identity, not a shared one, the same reasoning
   that already kept those two collections separate from the start.

The composition-root exception is a third, different kind: `agents/sdk.py` and
`memory/factory.py` are each the one place in their package allowed to import concrete
classes across every subpackage, to wire a real end-to-end caller (mirroring `cli.py`'s
existing role at the top level) — documented as the deliberate exception it is, not a
silent breach of the no-cross-import rule.

A fourth exception: `evaluation.policies.{fixed,heuristic,learned}` import
`models.capability_registry.ModelCapabilityRegistry` directly (a concrete class, not a
`core.protocols` interface) to resolve a tier name (`"cheap"`/`"mid"`/`"capable"`) to a
real `model_id`. This is deliberately the one place that resolution happens — `agents`
itself never imports `agentforge.models`; a concrete `BudgetController` implementation
resolves the tier *before* returning its `StepBudget`, so `StepBudget.model_tier` is
already a real `model_id` string by the time `agents.strategies.plan_and_execute`
reads it. `evaluation` depending on `models` directly (rather than through a
`core.protocols` shape) is acceptable here because `evaluation` is itself an
application-level package that composes real subsystems for scoring/experimentation,
the same category `agents/sdk.py`'s composition-root exception already covers, not a
new precedent for arbitrary cross-package imports.

A fifth exception, two more composition roots of the same kind as `agents/sdk.py` and
`cli.py`:

- **`scenarios/harness.py`**: `scenarios/runner.py`'s own docstring reserves "the
  actual tool-calling composition" for the project's composition root; that originally
  meant `cli.py` alone. `cli.py`'s `_cmd_scenarios_run`/`_cmd_evaluate_run_scenarios`
  inlined ~150 lines building live Jaeger/Prometheus/OpenSearch/OFREP `httpx` clients,
  a `FaultInjector`, and `agents.sdk` wiring — logic the `/v1/benchmarks` route needed
  too. `scenarios/harness.py`'s `run_golden_scenario`/`score_scenario_run` extract
  that composition into one shared, importable place; `cli.py` was rewritten to call
  it rather than duplicating it.
- **`api/v1/*`**: each router (`agent_tasks`, `retrieval`, `data_sources`, `memory`,
  `tools`, `benchmarks`, `evaluations`, `models`) is a thin HTTP wrapper over real
  functions in `agents.sdk`, `memory.factory`, `tools.registry`/`executor`,
  `retrieval.factory`, `evaluation.regression_store`, `scenarios.harness`, and
  `models.capability_registry` — the same composition-root role `cli.py` plays for
  the command line, now for the dashboard.

Both are independent composition roots, not one depending on the other: `api/v1/
agent_tasks.py` duplicates (rather than imports) `cli.py`'s private "run in the
background, optionally publish every event to Redis" wiring, since reaching into
`cli.py`'s private helpers from `api` would make the CLI a dependency of the API
server, which is exactly backwards.

## 4. Storage responsibilities and database choices

| Store | Responsibility | Why this store, not an alternative |
|---|---|---|
| **PostgreSQL** | System of record: `AgentState`/DAG state, append-only `agent_execution_events` + state snapshot (Section 6), `memory_records` — one wide table for all five memory kinds, JSONB `metadata`/`source_refs`, model/tool call ledger (cost+latency+tokens — the data the research contribution measures against), evaluation results, ingestion lineage, lexical half of hybrid search via `tsvector` | Transactional integrity for run state is non-negotiable (a crashed run must resume consistently); a mature async driver (`asyncpg`) exists; `tsvector` gives "good enough" lexical search without adding Elasticsearch/OpenSearch as a second search system to operate |
| **Qdrant** | Dense vector store: `agentforge_chunks` (ingested chunk embeddings — source/docs/logs/traces) and `agentforge_memory` (embeddable memory records — semantic/episodic/procedural kinds only; working/session are never embedded) as two separate, independently-schemaed collections | Needs payload-based filtering (e.g. "only chunks from cartservice", "only this tenant's facts") and hybrid dense+filter search at once; `pgvector` could do this at small scale, but the user specified Qdrant and it buys native support for this without Postgres extension management — revisit only if operational cost of running a second DB outweighs that benefit |
| **Redis** | Ephemeral only: in-flight run scratchpad, per-resource (model/tool) concurrency and rate limiting via semaphores backed by Redis counters, pub/sub fan-out for live observability streaming to connected clients, short-TTL retrieval-query cache | Sub-millisecond access for hot ephemeral state; natural pub/sub primitive for SSE/WebSocket fan-out; keeping this data out of Postgres avoids write amplification on the system of record for data nobody needs after the run ends |
| **Object storage (deferred)** | Raw ingested document/log blobs too large to duplicate into Postgres/Qdrant payloads | Not built yet — flagging it now so "we'll just put it in Postgres" doesn't become an unexamined default once ingestion volume grows; revisit once that volume actually grows |

## 5. Asynchronous execution architecture

- Every I/O-crossing call (model request, tool call — including HTTP to Jaeger/Prometheus/
  the log backend, DB query, vector search) is `async def`.
- The Orchestration Engine executes a `Plan` (DAG) as an asyncio task graph: nodes with no
  unmet dependency run concurrently via `asyncio.TaskGroup`; a node awaits all of its
  `depends_on` predecessors before starting.
- Per-resource concurrency limits (a model provider's rate limit, a tool's backend rate
  limit) are enforced with `asyncio.Semaphore` keyed by resource, not a single global
  limiter — a slow log backend should not starve trace queries.
- CPU-bound work — a locally-run reranker or embedding model, if a hosted API isn't used
  for that step — runs via `loop.run_in_executor` against a process pool, not inline on the
  event loop. **Tradeoff**: hosted embedding/rerank APIs trade a per-call cost and network
  latency for zero local infra; a local model trades that away for GPU/CPU provisioning and
  operational complexity. This decision was made with real documents once the
  retrieval infrastructure was built, rather than guessed ahead of that.
- Long-running investigations run as background tasks. For the solo-engineer, low-
  concurrency stage this is FastAPI's `BackgroundTasks`; a real task queue (`arq` on Redis,
  or Celery) is named explicitly as the upgrade once concurrent multi-run load actually
  matters — not built until then, to keep infra proportional to actual need.

## 6. State persistence and checkpointing strategy

`InvestigationRun` is the aggregate root. Two complementary persistence mechanisms, chosen
together deliberately rather than picking one:

- **`run_events`** (Postgres, append-only): every DAG node transition
  (`pending→running→done/failed/skipped`), every tool/model call, every budget allocation
  decision. This is the full history — it gives replayability, debuggability, and feeds
  Observability (Section "Observability") for free, since the event log *is* the
  observability feed.
- **`run_state`** (Postgres, JSONB snapshot column on `InvestigationRun`): the current
  materialized DAG + budget state, updated at the same checkpoint. This gives O(1) resume
  without replaying the full event log for every resume.

**Tradeoff being made explicitly**: an event-log-only design is simpler but makes resume
O(n) in run length; a snapshot-only design is fast to resume but loses replay/audit value.
Keeping both costs one extra write per checkpoint and is judged worth it given how directly
replayability serves both debugging and the Evaluation Harness.

**Checkpoint granularity**: per DAG node, not sub-node. A node (one tool call, one model
call, one retrieval step) is the natural retry/resume unit; checkpointing inside a node's
execution would add complexity (partial-call state) for a benefit that doesn't materialize
at this system's call latencies (seconds, not hours).

**Idempotency**: every tool/model call carries an idempotency key derived from
`(run_id, node_id, attempt)`. A resumed run re-entering a node that already completed reads
the recorded result from `run_events` instead of re-executing — this is what prevents a
resume from double-spending budget or re-triggering a side-effecting call.

## 7. Error handling and failure recovery

The exception hierarchy from Section 2 maps to a specific recovery policy per category —
listed because "have an exception hierarchy" is not the same as "have a recovery policy":

| Error | Recovery |
|---|---|
| `ModelProviderError` (transient: rate limit) | Retry with bounded exponential backoff + jitter, then mark node `failed` |
| `ModelProviderError.ContextLengthExceededError` | Not retried as-is — surfaced to the memory subsystem's context-management logic to trim/summarize and retry once; if still too long, node fails |
| `ToolExecutionError` (incl. timeout) | Retry with bounded backoff; after exhausting attempts, mark node `failed` and let the Planner decide whether to replan around the missing evidence |
| `RetrievalError` | Retry once; on repeated failure, proceed with whatever evidence is already available rather than blocking the whole run, and flag the gap in the final report |
| `PlanningError` | Not retried blindly — surfaced to the Orchestrator, which halts the run rather than guessing what to do next |
| `BudgetExhaustedError` | **Terminal, never retried.** Triggers graceful degradation: the run ends with status `budget_exhausted` and returns the best available partial report, explicitly flagged as budget-limited |
| `PersistenceError` | **Never silently swallowed.** Surfaced immediately and halts the run — losing run-state integrity is treated as worse than a failed investigation |

**Cross-cutting rule, enforced architecturally, not just by convention**: any node that
fails or is skipped, and any budget shortfall, is recorded in `run_events` and must appear
in the final report. The system does not let a model "fill in" missing evidence — this is
the architectural enforcement of the user's "never fabricate data" rule: gaps are visible,
never papered over.

## 8. Security and permission boundaries

- **Tool input validation**: every `Tool` declares a Pydantic `input_schema`; input is
  validated before execution. No tool constructs raw shell commands or SQL from model
  output — tool implementations take structured, typed arguments only.
- **Read-only by default**: every OTel Demo tool adapter (`search_traces`/`get_trace`,
  `query_metrics`/`get_service_health`, `query_logs`, `get_service_dependencies`,
  `search_source_code`) is read-only. Fault injection is not a *tool* the
  investigation agent can call at all — `agentforge.scenarios.FaultInjector` is a
  separate harness invoked only by `agentforge scenarios run`/the eval harness, never
  registered in the investigation agent's own `ToolRegistry`; the agent cannot inject a
  fault into its own investigation.
- **Write actions require explicit human approval, never autonomous remediation**:
  `github_issue_create` is the only write-level tool in the codebase. It's
  approval-gated via the existing `ApprovalPolicy` mechanism (`AutoDenyApprovalPolicy`,
  the default everywhere, means it creates nothing unattended) and defended by a
  second, independent guard beyond approval: it's hardcoded at build time to one
  operator-configured test repository (`settings.github_test_repo`), never an argument
  the model/caller can supply. Every other tool in the codebase, including
  `postgres_list_tables` (a fixed SQL template executed inside a real `START
  TRANSACTION READ ONLY`, not merely labeled read-only), is read-only. There
  is no remediation tool of any kind (no "restart service," "deploy," "scale") —
  the investigation agent can only report and, with explicit approval, file a
  test-repo issue.
- **Filesystem sandboxing**: source-read tools are constrained to a fixed root
  (the ingestion pipeline's `data/raw/<source>/` for `source_code_search`, the pinned
  OTel Demo checkout for `search_source_code`); path-traversal outside that root is
  rejected before any filesystem call.
- **Network egress allow-list**: tool HTTP calls are limited to a configured set of backend
  URLs (Jaeger/Prometheus/OpenSearch/GitHub endpoints); a tool cannot be driven by model
  output into calling an arbitrary URL.
- **Secrets handling**: model API keys and DB credentials come from environment
  configuration, never committed, never logged. The cost/token ledger records *amounts*,
  not prompt/response content, so it can't leak secrets that happened to appear in a model
  call.
- **Auth**: a single static API key (`Settings.api_auth_token: SecretStr |
  None`), checked by `api/auth.py::require_api_key` against the `Authorization: Bearer
  <token>` header on every `/v1/*` route (including read-only ones — this surface
  exposes memory/evaluation/retrieval data, not just state-changing actions). Fails
  closed: an unconfigured token means every `/v1/*` route returns 503, never a silent
  "no auth required" fallback. No user database, no JWT/session/login system — this
  stays a solo-engineer/single-dashboard system, just no longer an *unauthenticated*
  one. `/` and `/health` stay open, matching their earlier behavior before this auth
  mechanism existed. The versioned SSE route (`GET
  /v1/agent-tasks/{task_id}/events/stream`) is gated by the same dependency as every
  other `/v1/*` route, closing the gap the earlier unversioned SSE route left open
  (anyone who could reach the API and knew a `task_id` could subscribe
  unauthenticated). Multi-tenancy (user-scoped data, per-tenant auth) is still not
  built — this is one shared API key for one operator, not a multi-user system —
  revisit if that changes.

## 9. Testing strategy

| Test level | Target | Approach |
|---|---|---|
| Unit | Each subsystem in isolation | Tested against its `Protocol` using test-only fakes defined in the test module — never shipped as "real" implementations |
| Integration | Ingestion, Retrieval, Memory, Orchestration against real infra | Run against **real** Postgres/Qdrant (and a real OTel Demo instance, for the reference application) via docker-compose, not mocks. **Tradeoff, stated explicitly**: mocking the database is exactly the kind of mock/real divergence that causes production-shaped bugs to hide; integration tests pay the cost of real infra to avoid that, and fakes stay confined to the unit level |
| Contract | OTel Demo tool adapters | Tests against a running OTel Demo instance, marked `@pytest.mark.integration`, skipped by default, run explicitly — because they require the demo stack to be up |
| Evaluation (golden scenario) | End-to-end investigation accuracy/cost/latency | Run on demand only, never on every commit — these call real models and cost real money; results feed `evaluation/` regression tracking, not CI gating |
| Property-based | Budget Controller invariants | `spent_* ≤ total_*` always holds; allocations across concurrent nodes never sum above the remaining budget |

No test suite asserts a specific benchmark number until that number has actually been
produced by a real evaluation run (see `RESEARCH_PLAN.md`'s honesty commitments).
