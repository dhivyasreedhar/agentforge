# ADR 0001: Core Architecture Decisions

## Status

Accepted (design phase — no code implements this yet; see `docs/ROADMAP.md`).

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

**Why not chosen as the only model**: a linear loop is genuinely simpler and is in fact
what Phase 4–5 build first — but incident investigation has naturally parallel
sub-questions (e.g. "check service A's traces" and "check service B's metrics" don't
depend on each other), and the research contribution (budget allocation across steps)
is only interesting to measure once there's more than one step to allocate across
concurrently. The DAG/concurrency model is adopted as the target architecture from Phase 8
onward rather than retrofitted later, so Phases 4–7 are built against interfaces
(`Planner`, `Orchestrator`) that don't have to change shape when DAG execution lands.

### 3. Dual checkpointing: append-only event log + materialized state snapshot

**Decision**: every DAG node's checkpoint writes both an append-only `run_events` record
and updates a `run_state` JSONB snapshot, rather than only one of the two.

**Alternative considered**: event-log-only (simpler, single write path, full
replayability) or snapshot-only (simpler, fast resume, no replay).

**Why not chosen**: event-log-only makes resuming a long run O(n) in the number of past
events; snapshot-only loses the replay/audit trail that both debugging and the
Observability subsystem (Phase 10) and Evaluation Harness (Phase 11) depend on. The extra
write per checkpoint is accepted because both properties (fast resume, full replay) are
actually needed by name in later phases already on the roadmap — this isn't speculative
future-proofing, it's avoiding a known rework.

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
with or substitutes for a bare adapter anywhere one is expected.

## Consequences

- Operating three datastores (Postgres, Qdrant, Redis) from Phase 4 onward is more
  infrastructure than a single-database design, accepted for the retrieval and ephemeral-
  state reasons above — but infra is still introduced per-phase (Qdrant isn't stood up
  until Phase 7 actually needs it; Redis not until Phase 5), not all three on day one.
- The DAG/concurrency model means Phases 4–5's simpler linear loop must be built against
  the `Planner`/`Orchestrator` interfaces from the start, even though early phases don't
  yet exercise real concurrency — a small amount of apparent over-abstraction early,
  traded against not reshaping those interfaces later.
- Keeping the Budget Controller a no-op/fixed-policy stub through Phases 4–11 (with a real
  adaptive implementation only in Phase 12) means the interface exists long before its
  real implementation — acceptable because the interface itself is cheap, and the
  alternative (adding it retroactively in Phase 12) would require re-touching every
  subsystem that consults it.

## References

- `docs/ARCHITECTURE.md` — full design these decisions are drawn from
- `docs/DATA_FLOW.md` — where the Budget Controller and checkpointing appear in the
  actual request flow
- `docs/RESEARCH_PLAN.md` — why the Budget Controller's isolation matters for the
  research contribution
- `docs/ROADMAP.md` — when each piece actually gets built
