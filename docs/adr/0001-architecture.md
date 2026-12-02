# ADR 0001: Core Architecture Decisions

## Status

Accepted. Decisions 2, 3, and 5 are real as of Phase 4; decision 1 is real as of
Phase 4 (Postgres) and Phase 7 (Qdrant); decision 4 (the Budget Controller) is still
design-only — see `docs/ROADMAP.md` for what's real vs. not yet built.

## Context

AgentForge needs a small number of foundational decisions fixed early because they are
expensive to reverse once subsystems are built against them: how storage responsibilities
split across PostgreSQL/Qdrant/Redis, how execution is concurrent, how planning works,
and where the project's original research contribution (adaptive budget-aware execution)
structurally lives. Full rationale and alternatives for each is in `docs/ARCHITECTURE.md`;
this ADR records the decisions themselves and why each was chosen over the main
alternative considered.

## Decisions

### 1. Three-store split: PostgreSQL (system of record), Qdrant (dense vectors), Redis (ephemeral)

**Decision**: PostgreSQL owns all durable, transactional state (run/DAG state, event log,
episodic memory, cost/token ledger, evaluation results, lexical search). Qdrant owns dense
vector search only (ingested chunk embeddings, semantic-memory facts). Redis owns nothing
durable — only in-flight scratchpad, rate-limit counters, and pub/sub.

**Alternative considered**: `pgvector` inside Postgres instead of a separate Qdrant
instance, avoiding a second database to operate.

**Why not chosen**: the retrieval design (Section 1, `ARCHITECTURE.md`) needs
payload-filtered hybrid search (e.g. restrict to one service's chunks) at a point where
`pgvector` would need extension-level tuning to match what Qdrant gives natively. The
operational cost of a second datastore is accepted in exchange for not fighting Postgres
extensions for a core capability (retrieval) the whole reference application depends on.
This is revisited if Qdrant's operational cost turns out to outweigh that benefit once
real ingestion volume exists (Phase 7).

### 2. Async-first execution with a DAG-based Orchestration Engine

**Decision**: every I/O-crossing call is `async def`; the Orchestration Engine executes
an investigation's `Plan` as an asyncio task graph, running unblocked DAG nodes
concurrently and enforcing per-resource (not global) concurrency limits.

**Alternative considered**: a simpler linear/sequential step loop (no DAG, no
concurrency), closer to a basic ReAct loop.

**Why not chosen as the only model**: a linear loop is genuinely simpler — it ships as
one of Phase 4's three interchangeable strategies (`react`), not instead of the DAG
model — but incident investigation has naturally parallel sub-questions (e.g. "check
service A's traces" and "check service B's metrics" don't depend on each other), and
the research contribution (budget allocation across steps) is only interesting to
measure once there's more than one step to allocate across concurrently. The
DAG/concurrency model was adopted as the target architecture from the start and shipped
as such directly in Phase 4 (`plan_and_execute`/`planner_executor_verifier`, both real
concurrent-DAG execution, not retrofitted onto a linear loop later) — the original plan
below to defer it until "Phase 8" was superseded once Phase 4 absorbed that scope
outright (see the reordering note in `docs/ROADMAP.md`).

### 3. Dual checkpointing: append-only event log + materialized state snapshot

**Decision**: every DAG node's checkpoint writes both an append-only `run_events` record
and updates a `run_state` JSONB snapshot, rather than only one of the two.

**Alternative considered**: event-log-only (simpler, single write path, full
replayability) or snapshot-only (simpler, fast resume, no replay).

**Why not chosen**: event-log-only makes resuming a long run O(n) in the number of past
events; snapshot-only loses the replay/audit trail that both debugging and the
Observability subsystem (Phase 9) and Evaluation Harness (Phase 10) depend on. The extra
write per checkpoint is accepted because both properties (fast resume, full replay) are
actually needed by name in later phases already on the roadmap — this isn't speculative
future-proofing, it's avoiding a known rework. Real as of Phase 4:
`agents.checkpoint.{InMemoryCheckpointStore, PostgresCheckpointStore}` implement exactly
this dual design (`agent_task_state` snapshot + append-only `agent_execution_events`).

### 4. Budget Controller as a distinct subsystem, not a parameter of the Model Gateway

**Decision**: budget allocation (model tier choice, retrieval depth) is a separate
`BudgetController` subsystem that the Orchestration Engine consults per DAG node, not
logic embedded inside the Model Gateway or the Planner.

**Alternative considered**: fold budget decisions into the Model Gateway (it already sees
every call's cost) or into the Planner (it already decides what work happens).

**Why not chosen**: embedding budget logic in the Gateway would make it the only place
that can affect cost, missing retrieval-depth decisions entirely (retrieval cost is real
but isn't a model call). Embedding it in the Planner would conflate "what should happen"
with "how expensively should it happen" — exactly the two things the research plan
(`RESEARCH_PLAN.md`) needs to vary independently to compare fixed vs. adaptive budget
policies cleanly. A distinct subsystem keeps that comparison a matter of swapping one
`BudgetController` implementation, not rewriting the Planner or Gateway.

### 5. `Protocol`-based structural typing for all swappable interfaces

**Decision**: `ModelProvider`, `Tool`, `Retriever`, `MemoryStore`, `Planner`,
`BudgetController`, `EvaluationMetric` are all `typing.Protocol`, not abstract base
classes.

**Alternative considered**: ABCs with required method implementations enforced by
inheritance.

**Why not chosen**: the project's explicit goal is to favor modular abstractions over
framework lock-in — a new model provider or tool implementation should never be required
to inherit from an AgentForge base class, only to match a shape. This also means test
doubles (Section 9, `ARCHITECTURE.md`) satisfy these interfaces for free, with no shared
base class to maintain. Validated for real in Phase 2: every one of `agentforge.tools`'s
adapters (Python function, REST, OpenAPI, MCP, database query) implements `Tool` purely
by shape, registered as a plain `(ToolDefinition, handler)` pair — none of them subclass
anything. Validated again in Phase 3: `agentforge.models.providers`' adapters (OpenAI,
Anthropic, local/OpenAI-compatible) implement `ModelProvider` the same way, and
`ModelGateway` itself also satisfies `ModelProvider` purely by shape, so it composes
with or substitutes for a bare adapter anywhere one is expected. Validated a third and
fourth time in Phase 4 and Phase 8: `agentforge.agents.checkpoint`'s two `CheckpointStore`
implementations and `agentforge.memory.store`'s two `MemoryStore` implementations
satisfy their protocols the same way — plus two narrower structural protocols
(`ToolCatalog`/`ToolExecutorProtocol` in Phase 4, `MemoryWriter` in Phase 8) that let
`agents` depend on `tools`'/`memory`'s real shape without ever importing their concrete
modules.

## Consequences

- Operating three datastores (Postgres, Qdrant, Redis) from Phase 4 onward is more
  infrastructure than a single-database design, accepted for the retrieval and ephemeral-
  state reasons above — but infra is still introduced per-phase (Qdrant isn't stood up
  until Phase 7 actually needs it; Redis not until Phase 9), not all three on day one.
- The DAG/concurrency model shipped directly in Phase 4 rather than being deferred —
  `react` (the simpler linear loop) and the two DAG-based strategies are three
  interchangeable implementations of the same `ExecutionStrategy` shape from day one,
  so no interface had to be reshaped once concurrency actually landed.
- Keeping the Budget Controller a no-op/fixed-policy stub through Phases 4–10 (with a
  real adaptive implementation only in Phase 11) means the interface exists long before
  its real implementation — acceptable because the interface itself is cheap, and the
  alternative (adding it retroactively in Phase 11) would require re-touching every
  subsystem that consults it. The fixed-policy budget *enforcement* every strategy
  actually uses today (`agents.budget`) is deliberately a separate, simpler mechanism
  from this `BudgetController` interface, not an early implementation of it.

## References

- `docs/ARCHITECTURE.md` — full design these decisions are drawn from
- `docs/DATA_FLOW.md` — where the Budget Controller and checkpointing appear in the
  actual request flow
- `docs/RESEARCH_PLAN.md` — why the Budget Controller's isolation matters for the
  research contribution
- `docs/ROADMAP.md` — when each piece actually gets built
