# AgentForge Roadmap

Status column reflects reality, not intent — updated as phases actually complete. Every
phase follows the same cycle before any code is written: inspect the repo as it actually
stands, propose an implementation plan, get it approved, implement, run tests for real,
report actual results and limitations. See `docs/progress-log.md` for the dated record of
what actually happened per phase.

Each phase lists its infra additions explicitly — infra is introduced only in the phase
that actually uses it, never ahead of need.

**Reordering note**: the original roadmap put ingestion at (old) Phase 3, after a
demo-specific agent loop; Phase 1 moved it to the front, splitting ingestion from
embeddings/hybrid-retrieval. This phase splits further: document processing & chunking
is now its own Phase 4, since it's a real subsystem in its own right (five chunking
strategies, not a one-line step inside "embeddings"), and "Embeddings & hybrid RAG"
(now Phase 5) will consume this phase's chunk output rather than re-chunking. Phases
6–11 below are the prior Phases 5–10, renumbered; their scope is otherwise unchanged.
See `docs/progress-log.md`'s Phase 4 entry for the full reasoning.

| # | Phase | Status |
|---|---|---|
| 0 | Foundations | **Done** |
| 1 | Data ingestion pipeline | **Done** |
| 2 | OTel Demo environment + minimal tool-using agent | Not started |
| 3 | Multi-step reasoning + universal tool registry | Not started |
| 4 | Document processing & chunking | **Done** |
| 5 | Embeddings & hybrid RAG | **Done** |
| 6 | DAG planning & dynamic replanning | Not started |
| 7 | Persistent memory & context management | Not started |
| 8 | Multi-model gateway | Not started |
| 9 | Observability | Not started |
| 10 | Evaluation harness | Not started |
| 11 | Adaptive budget-aware execution (research contribution) | Not started |

---

### Phase 0 — Foundations

**Scope**: Architecture documentation, then a separate code-scaffold turn: repo tooling
(`uv`, ruff, mypy, pytest), the `core` package (value objects + protocols), exception
hierarchy, structured logging, env config, a minimal CLI, a health-check API,
Dockerfile/docker-compose (optional Postgres/Qdrant/Redis), CI workflow.

**Exit criteria — met**: all six architecture documents written and internally
consistent; `uv sync`, `ruff check`/`format --check`, `mypy --strict`, and `pytest` (39
tests) all passed for real; a real Docker build + container smoke test succeeded.

**Infra introduced**: none (Postgres/Qdrant/Redis configured as optional in
docker-compose, never required).

### Phase 1 — Data ingestion pipeline

**Scope**: A reusable, config-driven ingestion pipeline: three connector types (local
directory, git repository via sparse+shallow clone, GitHub Contents API), four content
parsers (markdown, HTML, source code, structured log/tabular), normalized
`Document`/`DocumentMetadata` models in `core`, content hashing + deduplication,
incremental sync (connector-native change tokens with a content-hash fallback),
per-source manifests/checkpoints/reports, retry with backoff, GitHub-rate-limit-aware
handling, and `agentforge ingest {list-sources,run,stats}` CLI commands. No embeddings,
no retrieval, no agent reasoning — explicitly out of scope, deferred to later phases.

**Sources** (verified for license/size/structure before any download — see
`docs/DATA_SOURCES.md`): `open-telemetry/opentelemetry.io`, `open-telemetry/opentelemetry-demo`,
`kubernetes/website`, `danluu/post-mortems`, `logpai/loghub` — each ingested as a small,
reproducible subset (a specific sparse-checked-out subdirectory, or a specific
small file/directory via the GitHub API), never a full clone.

**Exit criteria — met, with real numbers**:
- All five sources ingested successfully in a real run: **55 documents, ~11MB on disk,
  zero failures** (`agentforge ingest run --all`).
- A second real run against the same five sources showed incremental sync working:
  **0 documents re-parsed, 100% skipped-as-unchanged**, with the two GitHub-API-backed
  sources making **zero** HTTP requests on the fast path (change-token match before any
  fetch).
- 116 unit tests (connectors against a real local git repo + `httpx.MockTransport`;
  parsers against valid and malformed input; pipeline against duplicate/incremental/
  malformed/connector-failure scenarios) + 10 integration tests against the five live
  sources, all passing for real.
- `ruff check`/`format --check` and `mypy --strict` clean.
- One real bug caught and fixed during the real run: the `opentelemetry-demo` source's
  config assumed Python and a non-recursive `Dockerfile` glob; the live repo showed the
  `email` service is actually Ruby. Corrected in `configs/ingestion/sources.yaml` before
  the numbers above were captured — see `docs/progress-log.md`.

**Infra introduced**: none (no DB — manifests/checkpoints/reports are local JSON/JSONL
under `data/processed/`, kept separate from `data/raw/`'s downloaded bytes; both
subtrees are gitignored).

### Phase 2 — OTel Demo environment + minimal tool-using agent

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

### Phase 3 — Multi-step reasoning + universal tool registry

**Scope**: Replace the single tool call with a ReAct-style loop over multiple steps. Add
the formal `Tool Registry` (typed registration/discovery per `ARCHITECTURE.md` Section 2),
so tools are declared once and discovered, not hard-wired into the loop. Add Redis-backed
session memory (the run's in-flight scratchpad) — the first real use of Redis, introduced
here because this is the first phase that needs it.

**Exit criteria**: a multi-tool investigation (e.g. trace query → source read → metric
query) completes in one run, with each step visible in the persisted event log; tool
registry supports registering a new tool without touching the orchestration loop.

**Infra introduced**: Redis.

### Phase 4 — Document processing & chunking

**Scope**: Document-type-aware processing and chunking of Phase 1's ingested
`Document`s (markdown, HTML, technical docs, Python source, other source code,
structured logs) into retrieval-sized `Chunk`/`ChunkMetadata` records. Five chunking
strategies, each a real implementation, not a stub: fixed-token (baseline), recursive
structure-aware (cascading separators, protects fenced code blocks as atomic units),
heading-aware (markdown/HTML, heading breadcrumbs), AST-aware (Python, via stdlib
`ast`) with a labeled heuristic fallback for every other language, and parent-child
hierarchical (markdown/HTML sections and Python classes as parents, recursively-split
children). Configurable chunk size/overlap/min/max tokens, content filtering, and
cross-document deduplication. `chunks.jsonl` + a `ChunkingReport` per `(source,
strategy)`. `agentforge chunks {list-strategies,run,analyze}` CLI commands — `analyze`
is the token-length-distribution/duplicate-rate/throughput/storage analysis report.
No embeddings, no vector store, no agent reasoning — deferred to Phase 5.

**Exit criteria — met, with real numbers**:
- All 5 strategies ran via `--compare` against the five real Phase 1 sources with
  **zero new network calls** (chunking reads already-ingested `documents.jsonl`):
  **21 `(source, strategy)` runs, 3,248 total chunks, ~5.0MB on disk, zero errors.**
- Incremental sync N/A by design (chunking has none — see `docs/CHUNKING_ANALYSIS.md`
  for why); re-running a strategy was verified to produce byte-identical `chunks.jsonl`
  output.
- 189 unit tests total (up from 116 after Phase 1): per-strategy tests covering empty
  documents, oversized single "words" forcing the hard-split fallback, a malformed
  Python snippet falling back from AST to recursive splitting without crashing, real
  Ruby/Go code exercising the heuristic boundary-finder, cross-document deduplication,
  and an end-to-end no-network test against a hand-written fixture corpus
  (`tests/fixtures/sample_corpus/`) covering every document type.
- `ruff check`/`format --check` and `mypy --strict` clean.
- Real, observed differences documented in `docs/CHUNKING_ANALYSIS.md`: heading-aware
  chunking produces ~2–2.5x more chunks at lower total token mass than fixed-token;
  parent-child's token mass runs 30–100% higher than heading-aware's, by design
  (parents and children both store content); `ASTChunker` never ran against real
  content this phase (no Python in the real corpus) and is honestly flagged as such.

**Infra introduced**: none (chunk storage is local JSONL, same convention as
`documents.jsonl`; the `cl100k_base` tokenizer vocabulary is vendored locally —
~1.6MB, committed — specifically so token counting never needs network access).

### Phase 5 — Embeddings & hybrid RAG

**Scope**: Build on Phase 4's chunks (not re-chunking from scratch): a local open-weight
embedding provider (`fastembed`, ONNX-based) + an optional hosted-API provider; Qdrant
indexing with incremental updates, embedding caching, and index version tracking; eight
retrieval strategies (dense, sparse/BM25, hybrid via RRF, metadata-filtered, cross-
encoder reranking, parent-child, query decomposition, bounded multi-hop); a token-
budgeted context assembler with redundancy removal and citation preservation; Recall@K/
MRR/nDCG evaluation against a hand-verified query set.

**Design deviation from the original sketch above, decided during implementation**: the
"lexical half into Postgres `tsvector`" idea from this doc's original draft was replaced
with a Qdrant-native sparse (BM25-compatible) vector instead — this is what the Phase 5
request actually specified ("implement a BM25-compatible sparse retrieval backend" via
Qdrant), and it avoids introducing Postgres as new infra for a capability Qdrant's named
sparse vectors already provide natively. No Postgres was added this phase.

**Exit criteria — met, with real numbers**:
- All five Phase 1/4 sources' chunks (1,246 total) indexed into Qdrant for real, both
  against an embedded-local store and a real `qdrant/qdrant:v1.20.2` server via
  docker-compose — identical retrieval results from both.
- A 20-query hand-verified benchmark (`configs/eval/retrieval_queries.yaml`) compared
  dense/sparse/hybrid/reranked/decomposition/multi-hop for real: reranking won on every
  metric (Recall@5 0.850, MRR 0.742, nDCG@5 0.766) at ~100-200x the latency cost; hybrid
  RRF did **not** outperform dense-only on MRR/nDCG on this corpus — a real, reported
  finding, not the "hybrid is always better" result that might have been assumed.
  Full results and analysis in `docs/RETRIEVAL_ANALYSIS.md`.
- 102 new unit tests (291 total project-wide) against a real embedded-local Qdrant +
  fake embedders, covering empty indexes, irrelevant queries, metadata filters, and
  duplicate documents/content, plus 2 new integration tests against real `fastembed`
  models — all passing.
- Two real bugs found and fixed while testing: an indexer correctness bug (manifest-
  based "skip unchanged" also skipped the Qdrant upsert, silently dropping chunks when
  pointed at a different Qdrant store) and an intra-batch duplicate-content
  re-embedding inefficiency. Both detailed in `docs/RETRIEVAL_ANALYSIS.md`.
- `ruff check`/`format --check` and `mypy --strict` clean.

**Infra introduced**: Qdrant (docker-compose, bumped from the Phase 0 placeholder pin
`v1.11.0` to `v1.20.2` to match the `qdrant-client` library version actually used).

### Phase 6 — DAG planning & dynamic replanning

**Scope**: Replace the fixed step sequence with a real `Planner` that builds a DAG from a
goal and revises it when new evidence changes the picture (`replan`). Orchestration
Engine gains real async concurrency (`TaskGroup` over unblocked nodes) and the
checkpointing/idempotency design from `ARCHITECTURE.md` Section 6.

**Exit criteria**: a scenario where early evidence changes the investigation's direction
produces a visibly revised DAG (not just a longer linear chain); a forced mid-run crash
and resume reaches the same final state without double-executing or double-spending
budget on any node.

**Infra introduced**: none new (uses Postgres from Phase 2).

### Phase 7 — Persistent memory & context management

**Scope**: Episodic memory (already partially present since Phase 2's persistence) and
semantic memory (distilled facts, written to Qdrant + Postgres) as first-class, queryable
stores. Token-aware context assembly: summarization/trimming strategy for what actually
goes into a model call's prompt, so investigations aren't bounded by a single model's
context window.

**Exit criteria**: a semantic fact learned in one run is retrievable and used in a later,
unrelated run on the same service; an investigation whose raw evidence would exceed the
active model's context window still completes, with the trimming/summarization decision
visible in the event log (not silent).

**Infra introduced**: none new.

### Phase 8 — Multi-model gateway

**Scope**: A second `ModelProvider` implementation — an open-weight model (hosted or
local, decided when this phase is actually planned, not guessed now) — plus routing and
fallback logic in the Model Gateway, with the unified cost/latency/token ledger from
`ARCHITECTURE.md` now meaningfully comparing two different providers.

**Exit criteria**: the same investigation goal produces comparable, separately-costed
runs against both providers; a forced failure of one provider demonstrates fallback to
the other without the run failing outright.

**Infra introduced**: none new (provider-dependent — a local open-weight model might add
a GPU-serving dependency, decided at plan time for this phase).

### Phase 9 — Observability

**Scope**: Real-time streaming of the structured events already being written to
`run_events` (Phase 2+), fanned out via Redis pub/sub to SSE/WebSocket API clients. A
run-replay capability (CLI or minimal UI) that reconstructs a run's timeline from
`run_events` alone.

**Exit criteria**: a client connected before a run starts sees node-level events live,
in order; replaying a completed run from stored events alone reproduces the same timeline
shown live.

**Infra introduced**: none new (Redis pub/sub, using the Redis from Phase 3).

### Phase 10 — Evaluation harness

**Scope**: Golden incident scenarios manufactured via the OTel Demo's feature-flag fault
injection (the eval-mode-only tool from `ARCHITECTURE.md` Section 8), each with a recorded
ground-truth root cause. Scoring on accuracy (vs. ground truth), cost, and latency.
Regression tracking across runs over time, stored in Postgres.

**Exit criteria**: at least a handful of golden scenarios exist, each reproducible on
demand; running the full set produces a scored report with real numbers, stored for
future regression comparison — no number in that report is asserted before this phase
actually runs it.

**Infra introduced**: none new.

### Phase 11 — Adaptive budget-aware execution (research contribution)

**Scope**: The `BudgetController` interface (declared since Phase 0, unimplemented until
now) gets a real implementation that allocates/reallocates token/$/time budget across
plan nodes based on estimated node value and remaining budget, choosing model tier
(Phase 8's gateway) and retrieval depth (Phase 5's hybrid retrieval) accordingly. Full
experimental design in `RESEARCH_PLAN.md`.

**Exit criteria**: an empirical comparison, using Phase 10's harness, of adaptive budget
allocation against the fixed-budget baselines defined in `RESEARCH_PLAN.md`, on accuracy-
per-dollar and accuracy-per-second — reported as whatever the numbers actually say,
including a null or negative result if that's what happens.

**Infra introduced**: none new.
