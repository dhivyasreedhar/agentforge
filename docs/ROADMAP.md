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
embeddings/hybrid-retrieval. A later phase split further: document processing & chunking
became its own phase, since it's a real subsystem in its own right (five chunking
strategies, not a one-line step inside "embeddings"), and "Embeddings & hybrid RAG" was
renumbered to consume that phase's chunk output rather than re-chunking. A later phase
still inserted a standalone, reusable tool execution framework as its own Phase 2, ahead
of "OTel Demo environment + minimal tool-using agent" (then Phase 3), since a tool-using
agent needs a registry/executor to exist first rather than building one ad hoc. This
phase repeats that pattern a third time: a standalone, provider-independent Model Gateway
is now its own Phase 3, inserted ahead of the (renumbered) OTel-demo phase for the same
reason — a tool-using *and model-calling* agent needs a real `ModelProvider` to make its
"one model call," so the Gateway has to exist first. Old Phase 9 ("Multi-model gateway")
is **removed outright**, not renumbered: its entire scope (a second provider, routing/
fallback, a unified cost ledger) is fully absorbed and exceeded by the new Phase 3 (three
providers from the start, a capability registry, reproducible comparison tasks). Old
Phases 3–8 shifted to 4–9; old Phases 10–12 land back on the *same* numbers they already
had (the +1 insertion and the −1 removal of old Phase 9 cancel out past that point).
`docs/progress-log.md` entries keep whatever phase number was current when each was
written (append-only, never renamed) — its "Phase 4" entry explains the chunking split,
its "Phase 2" entry explains the tool-framework insertion, and its "Phase 3" entry
(dated after this reordering) explains this one.

| # | Phase | Status |
|---|---|---|
| 0 | Foundations | **Done** |
| 1 | Data ingestion pipeline | **Done** |
| 2 | Universal tool execution framework | **Done** |
| 3 | Provider-independent model inference gateway | **Done** |
| 4 | OTel Demo environment + minimal tool-using agent | Not started |
| 5 | Multi-step reasoning | Not started |
| 6 | Document processing & chunking | **Done** |
| 7 | Embeddings & hybrid RAG | **Done** |
| 8 | DAG planning & dynamic replanning | Not started |
| 9 | Persistent memory & context management | Not started |
| 10 | Observability | Not started |
| 11 | Evaluation harness | Not started |
| 12 | Adaptive budget-aware execution (research contribution) | Not started |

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

### Phase 2 — Universal tool execution framework

**Scope**: A reusable, typed, asynchronous tool execution engine — not tied to the
OTel Demo or any one agent loop — covering five tool mechanisms (Python functions, REST
APIs, OpenAPI specs, MCP servers, read-only database queries). Typed models in `core`
(`ToolDefinition`, `ToolInvocation`, `ToolResult`, `ToolError`, `ToolPermission`,
`ToolExecutionTrace`); automatic JSON Schema generation; input/output validation;
async execution with timeouts, bounded exponential-backoff retry, and rate-limit
handling; parallel execution of independent invocations via a topological sort over
explicit `$ref` dependencies; a deterministic (structural, not LLM-semantic) tool
dependency graph; permission enforcement, human approval for write operations, and
idempotency; secret redaction and execution auditing before anything is traced or
logged. Seven real integrations: knowledge retrieval (wraps Phase 6/7's retrieval
stack), GitHub repository search/issue retrieval/commit+diff retrieval, a read-only
Postgres query tool, local source-code search, and local structured log queries.
`agentforge tools {list,inspect,run}` CLI commands.

**Exit criteria — met, with real numbers**:
- 62 new unit tests (353 total project-wide) covering every scenario the request named
  explicitly: invalid schemas, dependency violations (fabricated/unresolved `$ref`s),
  failed tools exhausting bounded retries, timeouts, duplicate (idempotent) requests,
  and unauthorized (approval-required) actions — against fakes for the engine itself,
  and `httpx.MockTransport` + a vendored real OpenAPI spec snapshot for the REST/OpenAPI
  adapters.
- 14 new integration tests, all run for real this phase: GitHub repository search/issue
  list/commit list+get against the live GitHub API (including a `$ref`-chained
  commit-list-into-commit-get call); a real local MCP server (official `mcp` SDK,
  genuine stdio subprocess, not a mock) for tool discovery and invocation; a real
  Postgres container, including a genuine `START TRANSACTION READ ONLY` rejecting a
  write that bypassed the tool's own SQL-template guard; source-code search and log
  query against the real data Phase 1 ingested; knowledge retrieval against the real
  Phase 6/7 hybrid retrieval stack.
- `ruff check`/`format --check` and `mypy --strict` clean.
- Two real, unrelated port collisions found and fixed on the development machine: a
  native Homebrew Postgres already owned `localhost:5432`, and a *second*, separate
  native Postgres 18 install already owned `localhost:5433` — `docker-compose.yml`'s
  Postgres service now maps to host port 5434, verified free via `lsof` before use, with
  both prior collisions documented inline so the mapping isn't "fixed" back into a third
  collision later.
- One real CLI bug found and fixed while exercising the CLI by hand against live
  services: `agentforge tools run <unknown-tool>` printed a raw Python traceback instead
  of the same clean `{"error": ...}` JSON `tools inspect` already gave for the same
  situation — `_cmd_tools_run` now catches `ToolNotFoundError` explicitly.
- `GroundingViolationError` (the anti-fabrication mechanism) was extended during testing
  to support indexing into list-valued output fields (e.g. `invocation:id.output.
  commits.0.sha`), needed for the real GitHub commit-list-into-commit-get test — a
  literal is still never reinterpreted as a reference, only an explicit `$ref` is ever
  resolved, now including through lists as well as dicts.
- `docs/TOOLS.md` documents the open/closed registration mechanism: a new tool is added
  by writing one adapter-builder call and registering it in
  `integrations/registry_setup.py`, with no change to `tools/executor.py` required.

**Infra introduced**: none new (reuses Phase 0's docker-compose Postgres, now on host
port 5434 — see above — and Phase 6/7's Qdrant); `asyncpg`, `mcp`, and `jsonschema`
added as dependencies, each spiked and verified installable/working before being added.

### Phase 3 — Provider-independent model inference gateway

**Scope**: A provider-independent `ModelProvider` interface (chat completion,
structured output, tool calling, streaming, usage accounting, capability discovery) —
not tied to the OTel Demo or any one agent loop. Real adapters for OpenAI, Anthropic,
and local/OpenAI-compatible servers (Ollama); request/response normalization (message/
tool schema translation, structured-output validation); token usage tracking from
real provider-reported numbers only; configurable pricing metadata and cost accounting
(`ModelGateway` is the sole place a dollar figure is computed, from the capability
registry, never the adapters); context-window checks (a deliberately crude estimate,
pre-flight only); request timeouts, bounded retries, and rate-limit handling (same
`retry_after_seconds` pattern as `ConnectorRateLimitError`/`ToolRateLimitError`); a
simple, configurable (non-adaptive) routing/fallback baseline; opt-in response caching.
A config-driven model capability registry (`configs/models/registry.yaml`) — no
`model_id` or price hardcoded in any adapter. Reproducible model-comparison tasks
(instruction following, tool selection, structured output, grounded QA), scored
deterministically, recording real model identifiers, configuration, latency, usage,
and cost — and, for a local model, real hardware and throughput, not a "local
inference is free" assumption. `agentforge models {list,inspect,run,compare}` CLI
commands.

**Exit criteria — met, with real numbers**:
- A real local Ollama server (already running on the development machine, model
  `llama3.2:3b`) was exercised live: chat completion, streaming (with real final-chunk
  usage), structured output, the context-window guard, and the full comparison-task
  suite (5/5 tasks passed) — all for real, no mocks. `OpenAIProvider`/`AnthropicProvider`
  were exercised against their real, live, unauthenticated endpoints (genuine 401
  responses confirming the request reaches the right place) but **not** against a real
  authenticated call — no `OPENAI_API_KEY`/`ANTHROPIC_API_KEY` was configured this
  session, stated plainly rather than claimed as verified. Full detail in
  `docs/MODEL_PROVIDERS.md` and `docs/MODEL_COMPARISON.md`.
- Both providers' wire formats were verified against each provider's real, current,
  live-fetched documentation before implementation (not from memory) — see
  `docs/progress-log.md` for exactly what was fetched and what it said.
- A real, non-obvious finding: this local model's native tool-calling reliability
  differed across two different request shapes tried this session — an exploratory
  request with no explicit `tool_choice` produced malformed JSON once; the actual
  shipped adapter (always sends an explicit `tool_choice`) then succeeded for real 4
  separate times. Both observations reported in `docs/MODEL_COMPARISON.md`, not just
  the favorable one.
- 75 new unit tests (428 total project-wide) — wire-format translation for all three
  providers against hand-built, docs-verified fixtures and `httpx.MockTransport`;
  `ModelGateway` against a deterministic `FakeModelProvider` covering context-window
  rejection, unsupported-capability rejection, retry-exhaustion, timeout, fallback-
  chain success/`AllRoutesExhaustedError`, cache hit/miss, and cost-overwrite-from-
  registry-pricing. 7 new integration tests: 5 against the real local Ollama server,
  2 credential-gated (skipped — no keys configured).
- `ruff check`/`format --check` and `mypy --strict` clean.
- One real CLI bug found and fixed the same way as Phase 2's: `agentforge models run`
  against a provider that genuinely failed (no API key) printed a raw Python traceback
  instead of a clean `{"error": ...}` JSON response — `_cmd_models_run` now catches
  `ModelProviderError` explicitly.
- One real logging bug found and fixed: `httpx`'s own request-level INFO logging (a
  known rough edge flagged but not fixed in `docs/RETRIEVAL_ANALYSIS.md`) was actually
  corrupting `agentforge models compare`'s piped JSON output this time, not just
  cluttering a terminal — fixed in `core/logging.py` by setting the `httpx`/`httpcore`
  loggers to `WARNING`.

**Infra introduced**: none new (no new datastore; `httpx` — already a dependency — is
reused directly for all three adapters rather than adding each provider's own SDK).

### Phase 4 — OTel Demo environment + minimal tool-using agent

**Scope**: Stand up the OpenTelemetry Demo via docker-compose. Build read-only tool
integrations, registered through Phase 2's universal tool registry rather than invented
ad hoc, confirmed against the running demo (trace query, metric query, log query, source
reader — exact backends per `DATA_SOURCES.md`, confirmed not assumed). A single-step
agent loop: Phase 3's `ModelProvider`/`ModelGateway` (one frontier model), one tool call,
one model call, no planning/retrieval/memory yet. Persist the run in PostgreSQL. One
FastAPI endpoint to submit an investigation and one to fetch its result.

**Exit criteria**:
- OTel Demo reachable locally via documented `docker compose up` command.
- Each tool adapter has a passing contract test against the live demo.
- An end-to-end test: submit a real investigation via the API, get back a real model-
  generated answer referencing real tool output, persisted and re-fetchable.
- Reported token/cost/latency for that run comes from Phase 3's Model Gateway's actual
  response data, not an estimate.

**Infra introduced**: PostgreSQL, OTel Demo (docker-compose).

### Phase 5 — Multi-step reasoning

**Scope**: Replace the single tool call with a ReAct-style loop over multiple steps,
discovering and invoking tools through Phase 2's `ToolRegistry`/`ToolExecutor` (already
built, not reinvented here). Add Redis-backed session memory (the run's in-flight
scratchpad) — the first real use of Redis, introduced here because this is the first
phase that needs it.

**Exit criteria**: a multi-tool investigation (e.g. trace query → source read → metric
query) completes in one run, with each step visible in the persisted event log, using
Phase 2's tool execution framework end to end (no parallel/ad hoc tool-calling path).

**Infra introduced**: Redis.

### Phase 6 — Document processing & chunking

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
No embeddings, no vector store, no agent reasoning — deferred to Phase 7.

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

### Phase 7 — Embeddings & hybrid RAG

**Scope**: Build on Phase 6's chunks (not re-chunking from scratch): a local open-weight
embedding provider (`fastembed`, ONNX-based) + an optional hosted-API provider; Qdrant
indexing with incremental updates, embedding caching, and index version tracking; eight
retrieval strategies (dense, sparse/BM25, hybrid via RRF, metadata-filtered, cross-
encoder reranking, parent-child, query decomposition, bounded multi-hop); a token-
budgeted context assembler with redundancy removal and citation preservation; Recall@K/
MRR/nDCG evaluation against a hand-verified query set.

**Design deviation from the original sketch above, decided during implementation**: the
"lexical half into Postgres `tsvector`" idea from this doc's original draft was replaced
with a Qdrant-native sparse (BM25-compatible) vector instead — this is what the Phase 7
request actually specified ("implement a BM25-compatible sparse retrieval backend" via
Qdrant), and it avoids introducing Postgres as new infra for a capability Qdrant's named
sparse vectors already provide natively. No Postgres was added this phase.

**Exit criteria — met, with real numbers**:
- All five Phase 1/6 sources' chunks (1,246 total) indexed into Qdrant for real, both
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

### Phase 8 — DAG planning & dynamic replanning

**Scope**: Replace the fixed step sequence with a real `Planner` that builds a DAG from a
goal and revises it when new evidence changes the picture (`replan`). Orchestration
Engine gains real async concurrency (`TaskGroup` over unblocked nodes) and the
checkpointing/idempotency design from `ARCHITECTURE.md` Section 6.

**Exit criteria**: a scenario where early evidence changes the investigation's direction
produces a visibly revised DAG (not just a longer linear chain); a forced mid-run crash
and resume reaches the same final state without double-executing or double-spending
budget on any node.

**Infra introduced**: none new (uses Postgres from Phase 4).

### Phase 9 — Persistent memory & context management

**Scope**: Episodic memory (already partially present since Phase 4's persistence) and
semantic memory (distilled facts, written to Qdrant + Postgres) as first-class, queryable
stores. Token-aware context assembly: summarization/trimming strategy for what actually
goes into a model call's prompt, so investigations aren't bounded by a single model's
context window.

**Exit criteria**: a semantic fact learned in one run is retrievable and used in a later,
unrelated run on the same service; an investigation whose raw evidence would exceed the
active model's context window still completes, with the trimming/summarization decision
visible in the event log (not silent).

**Infra introduced**: none new.

### Phase 10 — Observability

**Scope**: Real-time streaming of the structured events already being written to
`run_events` (Phase 4+), fanned out via Redis pub/sub to SSE/WebSocket API clients. A
run-replay capability (CLI or minimal UI) that reconstructs a run's timeline from
`run_events` alone.

**Exit criteria**: a client connected before a run starts sees node-level events live,
in order; replaying a completed run from stored events alone reproduces the same timeline
shown live.

**Infra introduced**: none new (Redis pub/sub, using the Redis from Phase 5).

### Phase 11 — Evaluation harness

**Scope**: Golden incident scenarios manufactured via the OTel Demo's feature-flag fault
injection (the eval-mode-only tool from `ARCHITECTURE.md` Section 8), each with a recorded
ground-truth root cause. Scoring on accuracy (vs. ground truth), cost, and latency.
Regression tracking across runs over time, stored in Postgres.

**Exit criteria**: at least a handful of golden scenarios exist, each reproducible on
demand; running the full set produces a scored report with real numbers, stored for
future regression comparison — no number in that report is asserted before this phase
actually runs it.

**Infra introduced**: none new.

### Phase 12 — Adaptive budget-aware execution (research contribution)

**Scope**: The `BudgetController` interface (declared since Phase 0, unimplemented until
now) gets a real implementation that allocates/reallocates token/$/time budget across
plan nodes based on estimated node value and remaining budget, choosing model tier
(Phase 3's gateway) and retrieval depth (Phase 7's hybrid retrieval) accordingly. Full
experimental design in `RESEARCH_PLAN.md`.

**Exit criteria**: an empirical comparison, using Phase 11's harness, of adaptive budget
allocation against the fixed-budget baselines defined in `RESEARCH_PLAN.md`, on accuracy-
per-dollar and accuracy-per-second — reported as whatever the numbers actually say,
including a null or negative result if that's what happens.

**Infra introduced**: none new.
