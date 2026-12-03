# AgentForge Architecture

Status: **design only** — nothing described here is implemented yet. This document is the
target architecture that later phases (see `ROADMAP.md`) build toward incrementally. Where
a decision is genuinely open (e.g. the OTel Demo's log backend), that is stated explicitly
rather than asserted as fact.

AgentForge is a model-agnostic framework for building, running, and evaluating autonomous
LLM agents. Its reference application is autonomous engineering-incident investigation
against the [OpenTelemetry Demo](https://github.com/open-telemetry/opentelemetry-demo), a
realistic multi-service e-commerce app instrumented with traces, metrics, and logs, with a
built-in feature-flag service for injecting faults. See `DATA_SOURCES.md` for exactly what
data this pulls from the demo, and `RESEARCH_PLAN.md` for the project's original research
contribution — adaptive, budget-aware agent execution.

## 1. System architecture and data flow

The system is organized around eleven subsystems with explicit, narrow boundaries. Each
owns one responsibility and talks to its neighbors through typed interfaces (Section 2),
not shared mutable state.

```mermaid
flowchart TB
    subgraph Client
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
    # non-negotiable from day one, because the Budget Controller and the Phase 11
    # research contribution both depend on this data existing for *every* call,
    # not bolted on retroactively.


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

**Superseded by the real implementation, as of Phase 4 and Phase 8**: this section is
the original Phase 0 design sketch, kept here as historical illustration rather than
rewritten to track every later model exactly (it was already explicitly "illustrative,
not final" before any of this existed). `Plan`/`PlanNode`/`InvestigationRun` were
replaced outright by `ExecutionPlan`/`PlanStep`/`StepDependency`/`AgentTask`/
`AgentState` in Phase 4 (DAG dependencies are now a first-class, separately-validatable
edge list, not a per-node `depends_on` field); `SemanticFact` and the sketch
`MemoryStore` above were replaced by one uniform `MemoryRecord`/`MemoryQuery` shape and
a generic CRUD+query `MemoryStore` in Phase 8, covering all five memory kinds
(working/session/episodic/semantic/procedural), not just episodic+semantic. The real,
current shape of every model and protocol lives in `src/agentforge/core/{models,
protocols}.py` — read those directly rather than this sketch for anything that must be
accurate today.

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

Actual layout, as created by Phase 0's code scaffold (amended here from the original
draft tree to match what was actually built — see `docs/progress-log.md`'s Phase 0 entry
for the reconciliation):

```
agentforge/
├── src/agentforge/
│   ├── core/              # value objects, protocols, exceptions, config, logging, health — implemented
│   ├── agents/            # planning (DAG build/replan), orchestration (DAG execution,
│   │                      #   checkpointing), budget control, three execution
│   │                      #   strategies — real as of Phase 4
│   ├── ingestion/         # loaders, chunkers, embedders
│   ├── retrieval/         # dense + lexical search, reranker, multi-hop orchestration
│   ├── memory/            # working/session/episodic/semantic/procedural memory,
│   │                      #   write-policy gating, scoring/dedup/expiration, the
│   │                      #   multi-source context assembler — real as of Phase 8
│   ├── tools/             # typed tool registration/discovery (the Tool protocol's home)
│   ├── integrations/      # concrete tool adapters, incl. integrations/otel_demo/:
│   │                      #   real Jaeger/Prometheus/OpenSearch query tools,
│   │                      #   similar-incidents/incident-report tools — real as of
│   │                      #   Phase 5 (fault injection itself lives in scenarios/, below,
│   │                      #   never registered as a tool the agent can call)
│   ├── scenarios/         # fault-injection harness + golden scenarios (GoldenScenario,
│   │                      #   FaultInjector, run_scenario) — real as of Phase 5; depends
│   │                      #   only on core, no cross-package exception needed
│   ├── models/            # Model Gateway + provider adapters (frontier, open-weight)
│   ├── observability/     # structured events, OTel self-instrumentation, streaming
│   ├── evaluation/        # scoring/regression tracking over Phase 5's golden scenarios
│   └── api/               # FastAPI app
├── tests/                  # mirrors src/agentforge/*
├── docs/
├── configs/                # non-Python config data (prompt templates, eval scenarios) — empty until needed
├── data/                   # local data: ingestion fixtures, OTel Demo fault-injection
│                           #   experiment logs (data/incidents/) — gitignored contents
├── experiments/            # Phase 11 research experiment scripts/outputs — gitignored contents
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
   ToolCatalog`/`ToolExecutorProtocol` (Phase 4) are shaped to match `agentforge.tools.
   registry.ToolRegistry`/`tools.executor.ToolExecutor` exactly, and `MemoryWriter`
   (Phase 8) matches `agentforge.memory.manager.MemoryManager.write_episodic_summary`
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
   that already kept those two collections separate before this phase.

The composition-root exception is a third, different kind: `agents/sdk.py` and
`memory/factory.py` are each the one place in their package allowed to import concrete
classes across every subpackage, to wire a real end-to-end caller (mirroring `cli.py`'s
existing role at the top level) — documented as the deliberate exception it is, not a
silent breach of the no-cross-import rule.

## 4. Storage responsibilities and database choices

| Store | Responsibility | Why this store, not an alternative |
|---|---|---|
| **PostgreSQL** | System of record: `AgentState`/DAG state, append-only `agent_execution_events` + state snapshot (Section 6, real as of Phase 4), `memory_records` — one wide table for all five memory kinds, JSONB `metadata`/`source_refs` (real as of Phase 8), model/tool call ledger (cost+latency+tokens — the data the research contribution measures against), evaluation results, ingestion lineage, lexical half of hybrid search via `tsvector` | Transactional integrity for run state is non-negotiable (a crashed run must resume consistently); a mature async driver (`asyncpg`) exists; `tsvector` gives "good enough" lexical search without adding Elasticsearch/OpenSearch as a second search system to operate |
| **Qdrant** | Dense vector store: `agentforge_chunks` (ingested chunk embeddings — source/docs/logs/traces) and `agentforge_memory` (embeddable memory records — semantic/episodic/procedural kinds only; working/session are never embedded) as two separate, independently-schemaed collections, real as of Phase 7 and Phase 8 respectively | Needs payload-based filtering (e.g. "only chunks from cartservice", "only this tenant's facts") and hybrid dense+filter search at once; `pgvector` could do this at small scale, but the user specified Qdrant and it buys native support for this without Postgres extension management — revisit only if operational cost of running a second DB outweighs that benefit |
| **Redis** | Ephemeral only: in-flight run scratchpad, per-resource (model/tool) concurrency and rate limiting via semaphores backed by Redis counters, pub/sub fan-out for live observability streaming to connected clients, short-TTL retrieval-query cache | Sub-millisecond access for hot ephemeral state; natural pub/sub primitive for SSE/WebSocket fan-out; keeping this data out of Postgres avoids write amplification on the system of record for data nobody needs after the run ends |
| **Object storage (deferred)** | Raw ingested document/log blobs too large to duplicate into Postgres/Qdrant payloads | Not built in early phases — flagging it now so "we'll just put it in Postgres" doesn't become an unexamined default once ingestion volume grows; revisit in or after Phase 7 |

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
  operational complexity. This decision is deferred to Phase 7, made with real documents
  rather than guessed now.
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
| `ModelProviderError.ContextLengthExceededError` | Not retried as-is — surfaced to context-management logic (Phase 8) to trim/summarize and retry once; if still too long, node fails |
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
  `search_source_code`) is read-only (Phase 5). Fault injection is not a *tool* the
  investigation agent can call at all — `agentforge.scenarios.FaultInjector` is a
  separate harness invoked only by `agentforge scenarios run`/the eval harness, never
  registered in the investigation agent's own `ToolRegistry`; the agent cannot inject a
  fault into its own investigation.
- **Write actions require explicit human approval, never autonomous remediation**:
  `github_issue_create` (Phase 5) is the only write-level tool in the codebase. It's
  approval-gated via the existing `ApprovalPolicy` mechanism (`AutoDenyApprovalPolicy`,
  the default everywhere, means it creates nothing unattended) and defended by a
  second, independent guard beyond approval: it's hardcoded at build time to one
  operator-configured test repository (`settings.github_test_repo`), never an argument
  the model/caller can supply. Every other tool in the codebase, including
  `postgres_list_tables` (a fixed SQL template executed inside a real `START
  TRANSACTION READ ONLY`, not merely labeled read-only, Phase 2), is read-only. There
  is no remediation tool of any kind (no "restart service," "deploy," "scale") —
  Phase 5's investigation agent can only report and, with explicit approval, file a
  test-repo issue.
- **Filesystem sandboxing**: source-read tools are constrained to a fixed root
  (Phase 1's `data/raw/<source>/` for `source_code_search`, the pinned OTel Demo
  checkout for `search_source_code`); path-traversal outside that root is rejected
  before any filesystem call.
- **Network egress allow-list**: tool HTTP calls are limited to a configured set of backend
  URLs (Jaeger/Prometheus/OpenSearch/GitHub endpoints); a tool cannot be driven by model
  output into calling an arbitrary URL.
- **Secrets handling**: model API keys and DB credentials come from environment
  configuration, never committed, never logged. The cost/token ledger records *amounts*,
  not prompt/response content, so it can't leak secrets that happened to appear in a model
  call.
- **Multi-tenancy / auth**: explicitly **not** built yet. This is a solo-engineer system
  with a single caller today; adding API-key or user-scoped auth to the FastAPI layer is
  deferred until there is an actual second caller, rather than built speculatively.

## 9. Testing strategy

| Test level | Target | Approach |
|---|---|---|
| Unit | Each subsystem in isolation | Tested against its `Protocol` using test-only fakes defined in the test module — never shipped as "real" implementations |
| Integration | Ingestion, Retrieval, Memory, Orchestration against real infra | Run against **real** Postgres/Qdrant (and, from Phase 5, a real OTel Demo instance) via docker-compose, not mocks. **Tradeoff, stated explicitly**: mocking the database is exactly the kind of mock/real divergence that causes production-shaped bugs to hide; integration tests pay the cost of real infra to avoid that, and fakes stay confined to the unit level |
| Contract | OTel Demo tool adapters | Tests against a running OTel Demo instance, marked `@pytest.mark.integration`, skipped by default, run explicitly — because they require the demo stack to be up |
| Evaluation (golden scenario) | End-to-end investigation accuracy/cost/latency | Run on demand only, never on every commit — these call real models and cost real money; results feed `evaluation/` regression tracking, not CI gating |
| Property-based | Budget Controller invariants | `spent_* ≤ total_*` always holds; allocations across concurrent nodes never sum above the remaining budget |

No test suite asserts a specific benchmark number until that number has actually been
produced by a real evaluation run (see `RESEARCH_PLAN.md`'s honesty commitments).
