# AgentForge Roadmap

Status column reflects reality, not intent — updated as phases actually complete. Every
phase follows the same cycle before any code is written: inspect the repo as it actually
stands, propose an implementation plan, get it approved, implement, run tests for real,
report actual results and limitations. See `docs/progress-log.md` (created in Phase 0's
code-scaffold turn) for the dated record of what actually happened per phase.

Each phase lists its infra additions explicitly — infra is introduced only in the phase
that actually uses it, never ahead of need.

| # | Phase | Status |
|---|---|---|
| 0 | Foundations | **In progress** (this turn: architecture docs only) |
| 1 | OTel Demo environment + minimal tool-using agent | Not started |
| 2 | Multi-step reasoning + universal tool registry | Not started |
| 3 | Ingestion & hybrid RAG | Not started |
| 4 | DAG planning & dynamic replanning | Not started |
| 5 | Persistent memory & context management | Not started |
| 6 | Multi-model gateway | Not started |
| 7 | Observability | Not started |
| 8 | Evaluation harness | Not started |
| 9 | Adaptive budget-aware execution (research contribution) | Not started |

---

### Phase 0 — Foundations

**Scope**: Architecture documentation (this turn — `ARCHITECTURE.md`, `DATA_FLOW.md`,
`ROADMAP.md`, `RESEARCH_PLAN.md`, `DATA_SOURCES.md`, `adr/0001-architecture.md`). A
separate, later-approved plan covers the actual code scaffold: repo tooling (`uv`, ruff,
mypy, pytest), the `core` package (value objects + protocols from `ARCHITECTURE.md`
Section 2, no other subsystem yet), exception hierarchy, and `docs/progress-log.md`.

**Exit criteria**:
- All six architecture documents exist, are internally consistent, and assert no fact
  about the OTel Demo or any benchmark that hasn't been verified.
- (Code-scaffold sub-phase, separately approved) `uv sync`, lint, typecheck, and test all
  pass for real, with actual output reported.

**Infra introduced**: none.

### Phase 1 — OTel Demo environment + minimal tool-using agent

**Scope**: Stand up the OpenTelemetry Demo via docker-compose. Build read-only tool
adapters confirmed against the running demo (trace query, metric query, log query, source
reader — exact backends per `DATA_SOURCES.md`, confirmed not assumed). A single-step
agent loop: one `ModelProvider` implementation (one frontier model), one tool call, one
model call, no planning/retrieval/memory yet. Persist the run in PostgreSQL. One FastAPI
endpoint to submit an investigation and one to fetch its result.

**Exit criteria**:
- OTel Demo reachable locally via documented `docker compose up` command.
- Each tool adapter has a passing contract test against the live demo.
- An end-to-end test: submit a real investigation via the API, get back a real model-
  generated answer referencing real tool output, persisted and re-fetchable.
- Reported token/cost/latency for that run comes from the Model Gateway's actual response
  data, not an estimate.

**Infra introduced**: PostgreSQL, OTel Demo (docker-compose).

### Phase 2 — Multi-step reasoning + universal tool registry

**Scope**: Replace the single tool call with a ReAct-style loop over multiple steps. Add
the formal `Tool Registry` (typed registration/discovery per `ARCHITECTURE.md` Section 2),
so tools are declared once and discovered, not hard-wired into the loop. Add Redis-backed
session memory (the run's in-flight scratchpad) — the first real use of Redis, introduced
here because this is the first phase that needs it.

**Exit criteria**: a multi-tool investigation (e.g. trace query → source read → metric
query) completes in one run, with each step visible in the persisted event log; tool
registry supports registering a new tool without touching the orchestration loop.

**Infra introduced**: Redis.

### Phase 3 — Ingestion & hybrid RAG

**Scope**: Build the ingestion flow from `DATA_FLOW.md` for real: loaders for OTel Demo
source/docs, chunker, embedder, Qdrant writer, Postgres lexical (`tsvector`) writer. Build
hybrid retrieval: dense (Qdrant) + lexical (Postgres) + a reranker, plus multi-hop query
decomposition for questions that need more than one retrieval round.

**Exit criteria**: ingesting the demo's own source tree produces retrievable chunks;
a retrieval test demonstrates hybrid (dense+lexical) results outperforming either alone on
a small hand-labeled query set (reported honestly — including if it doesn't).

**Infra introduced**: Qdrant.

### Phase 4 — DAG planning & dynamic replanning

**Scope**: Replace the fixed step sequence with a real `Planner` that builds a DAG from a
goal and revises it when new evidence changes the picture (`replan`). Orchestration
Engine gains real async concurrency (`TaskGroup` over unblocked nodes) and the
checkpointing/idempotency design from `ARCHITECTURE.md` Section 6.

**Exit criteria**: a scenario where early evidence changes the investigation's direction
produces a visibly revised DAG (not just a longer linear chain); a forced mid-run crash
and resume reaches the same final state without double-executing or double-spending
budget on any node.

**Infra introduced**: none new (uses Postgres from Phase 1).

### Phase 5 — Persistent memory & context management

**Scope**: Episodic memory (already partially present since Phase 1's persistence) and
semantic memory (distilled facts, written to Qdrant + Postgres) as first-class, queryable
stores. Token-aware context assembly: summarization/trimming strategy for what actually
goes into a model call's prompt, so investigations aren't bounded by a single model's
context window.

**Exit criteria**: a semantic fact learned in one run is retrievable and used in a later,
unrelated run on the same service; an investigation whose raw evidence would exceed the
active model's context window still completes, with the trimming/summarization decision
visible in the event log (not silent).

**Infra introduced**: none new.

### Phase 6 — Multi-model gateway

**Scope**: A second `ModelProvider` implementation — an open-weight model (hosted or
local, decided when this phase is actually planned, not guessed now) — plus routing and
fallback logic in the Model Gateway, with the unified cost/latency/token ledger from
`ARCHITECTURE.md` now meaningfully comparing two different providers.

**Exit criteria**: the same investigation goal produces comparable, separately-costed
runs against both providers; a forced failure of one provider demonstrates fallback to
the other without the run failing outright.

**Infra introduced**: none new (provider-dependent — a local open-weight model might add
a GPU-serving dependency, decided at plan time for this phase).

### Phase 7 — Observability

**Scope**: Real-time streaming of the structured events already being written to
`run_events` (Phases 1+), fanned out via Redis pub/sub to SSE/WebSocket API clients. A
run-replay capability (CLI or minimal UI) that reconstructs a run's timeline from
`run_events` alone.

**Exit criteria**: a client connected before a run starts sees node-level events live,
in order; replaying a completed run from stored events alone reproduces the same timeline
shown live.

**Infra introduced**: none new (Redis pub/sub, using the Redis from Phase 2).

### Phase 8 — Evaluation harness

**Scope**: Golden incident scenarios manufactured via the OTel Demo's feature-flag fault
injection (the eval-mode-only tool from `ARCHITECTURE.md` Section 8), each with a recorded
ground-truth root cause. Scoring on accuracy (vs. ground truth), cost, and latency.
Regression tracking across runs over time, stored in Postgres.

**Exit criteria**: at least a handful of golden scenarios exist, each reproducible on
demand; running the full set produces a scored report with real numbers, stored for
future regression comparison — no number in that report is asserted before this phase
actually runs it.

**Infra introduced**: none new.

### Phase 9 — Adaptive budget-aware execution (research contribution)

**Scope**: The `BudgetController` interface (declared since Phase 0, unimplemented until
now) gets a real implementation that allocates/reallocates token/$/time budget across
plan nodes based on estimated node value and remaining budget, choosing model tier
(Phase 6's gateway) and retrieval depth (Phase 3's hybrid retrieval) accordingly. Full
experimental design in `RESEARCH_PLAN.md`.

**Exit criteria**: an empirical comparison, using Phase 8's harness, of adaptive budget
allocation against the fixed-budget baselines defined in `RESEARCH_PLAN.md`, on accuracy-
per-dollar and accuracy-per-second — reported as whatever the numbers actually say,
including a null or negative result if that's what happens.

**Infra introduced**: none new.
