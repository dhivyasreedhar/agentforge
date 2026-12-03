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
agent needs a registry/executor to exist first rather than building one ad hoc. A later
phase repeated that pattern a third time: a standalone, provider-independent Model
Gateway became its own Phase 3, inserted ahead of the (renumbered) OTel-demo phase for
the same reason — a tool-using *and model-calling* agent needs a real `ModelProvider` to
make its "one model call," so the Gateway has to exist first. Old Phase 9 ("Multi-model
gateway") was **removed outright** then, not renumbered: its entire scope (a second
provider, routing/fallback, a unified cost ledger) is fully absorbed and exceeded by the
new Phase 3 (three providers from the start, a capability registry, reproducible
comparison tasks).

This phase repeats that insertion pattern a fourth time, with a matching **double
removal**: a standalone, provider-independent *agent reasoning and execution engine* is
now its own Phase 4 — three interchangeable strategies (ReAct, Plan-and-Execute,
Planner-Executor-Verifier), DAG planning with explicit dependencies, budgets,
checkpointing/resume, human approval — inserted ahead of the OTel-demo phase, since a
demo-specific agent needs a real orchestration engine to exist first rather than being
built ad hoc inside the demo phase. Old Phase 5 ("Multi-step reasoning") and old Phase 8
("DAG planning & dynamic replanning") are both **removed outright**: their entire scope
is fully absorbed and exceeded by the new Phase 4 (three strategies, not one fixed
ReAct loop; explicit DAG dependencies and replanning from the start, not added later).
Old Phase 4 ("OTel Demo environment + minimal tool-using agent") narrows — its
"minimal tool-using agent" half is superseded by the new Phase 4's real engine — to
"OTel Demo environment + OTel-specific tool integrations," and shifts to Phase 5. Net
effect: this insertion (+1) against two removals (−2) shifts everything from old Phase 9
onward down by one, unlike the two prior insertions, which each canceled out exactly
against one matching removal. `docs/progress-log.md` entries keep whatever phase number
was current when each was written (append-only, never renamed) — its "Phase 4" entry
(backfilled once this reordering landed, since it was never written at the time) explains
the agent-engine insertion, and its "Phase 8" entry (this reordering) explains the memory
phase and the backfill together.

A later request expanded Phase 5's scope (no renumbering needed — this is a scope
change, not an insertion/removal): originally just "stand up the demo + read-only tool
integrations," it now also builds the fault-injection harness and golden scenarios
that were going to be built from scratch inside Phase 10. Phase 10 is narrowed in
return — it now only adds scoring/regression-tracking on top of the scenarios Phase 5
already built, rather than building the scenarios itself too. No other phase's number
changes.

| # | Phase | Status |
|---|---|---|
| 0 | Foundations | **Done** |
| 1 | Data ingestion pipeline | **Done** |
| 2 | Universal tool execution framework | **Done** |
| 3 | Provider-independent model inference gateway | **Done** |
| 4 | Stateful multi-step agent reasoning & execution engine | **Done** |
| 5 | OTel Demo reference application (incl. fault injection) | **Done** |
| 6 | Document processing & chunking | **Done** |
| 7 | Embeddings & hybrid RAG | **Done** |
| 8 | Memory & context management | **Done** |
| 9 | Observability | **Done** |
| 10 | Evaluation harness (scoring/regression over Phase 5's scenarios) | **Done** |
| 11 | Adaptive budget-aware execution (research contribution) | Implementation done; empirical comparison not yet run |
| 12 | Polished application & observability dashboard | Backend done, `make check` clean, live-verified; frontend built, `npm run build`/`lint`/`test` clean |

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

### Phase 4 — Stateful multi-step agent reasoning & execution engine

**Scope**: A standalone, provider-independent agent orchestration engine — not tied to
the OTel Demo — integrating Phase 2's tool registry/executor and Phase 3's model
gateway. Typed models in `core` (`AgentTask`, `ExecutionPlan`, `PlanStep`,
`StepDependency`, `AgentState`, `ExecutionEvent`, `EvidenceReference`,
`ExecutionResult`); execution plans as explicit-dependency DAGs, independently
cycle-detected/topologically scheduled (`agents/scheduler.py`); three interchangeable
execution strategies (ReAct-style iterative tool use; Plan-and-Execute with one bounded
replan on failure; Planner-Executor-Verifier with verifier-gated replanning up to
`max_replan_rounds`); a structured planner producing validated plans via a model's
structured-output mode; concurrent execution of independent DAG steps; `$ref`-based
step-to-step data flow with the same anti-fabrication guarantee as Phase 2's tool
`$ref`s (`agents/grounding.py`); fixed-policy execution budgets across steps/time/
tokens/dollars; dual event-log + state-snapshot checkpointing (`InMemoryCheckpointStore`,
`PostgresCheckpointStore`), resumable execution, cooperative cancellation; human
approval for write actions, reusing Phase 2's existing `ApprovalPolicy` mechanism rather
than reinventing one; structured `ExecutionEvent`s with concise decision summaries,
never raw model chain-of-thought. Three reference workflows (technical docs
investigation, GitHub issue investigation, multi-source engineering Q&A). A Python SDK
(`agents/sdk.py`) and `agentforge agent {run,run-workflow,status,events,resume,cancel,
approve}` CLI commands.

**Exit criteria — met, with real numbers**:
- 41 new unit tests under `tests/unit/agents/` (550 total project-wide): DAG scheduling
  (topological levels, cycle detection, incremental ready-steps), `$ref` grounding
  (resolution through nested dicts/lists, rejection of unresolved/malformed refs),
  budget-dimension exhaustion across all four dimensions, structured planning (valid
  plans, unknown-tool rejection, cyclic-plan rejection), verification, and the
  Plan-and-Execute strategy's control flow (dependency resolution through real prior
  step output, concurrent execution of independent steps with a timing assertion,
  one bounded replan after a failed step succeeding on retry, resuming a
  partially-completed plan without re-executing `done` steps, budget exhaustion halting
  before any tool call, and a write action correctly halting for approval then resuming
  after it).
- `ruff check`/`format --check` and `mypy --strict` clean.
- `PostgresCheckpointStore` verified live against the real compose Postgres (port 5434):
  save/load state, append/list events, missing-task-id handling, and a real
  `asyncpg`-returns-JSONB-as-a-plain-string finding (no custom codec needed, confirmed
  by a live spike before writing the final implementation).
- `agentforge agent run`/`run-workflow` executed for real end to end against real local
  infra (Postgres checkpointing, Qdrant-backed `knowledge_retrieval`, local Ollama
  `llama3.2:3b`): the run reaches a clean terminal `status` with real budget accounting
  from the model gateway's actual reported usage, no crashes, checkpointed and
  re-fetchable via `agent status`/`agent events`.
- **A real, reproducible local-model limitation found via this live testing, reported
  plainly rather than glossed over**: `llama3.2:3b` did not reliably call tools via
  either the ReAct strategy's native tool-calling (two separate live attempts both
  completed to `status: "done"` with the model answering conversationally instead of
  invoking `knowledge_retrieval`, despite an explicit directive goal) or the structured
  planner's `tool_name` field (observed omitting it entirely, or nesting it inside
  `tool_arguments`, across repeated live calls with the same prompt). This is the same
  class of finding Phase 3 already documented for this model's tool-calling reliability,
  now reconfirmed at the full-agent-loop level — not a defect in the engine's own logic:
  the anti-fabrication `PlanningError` guard correctly rejected the model's ungrounded
  plans rather than silently guessing a tool name. One real, narrow bug *was* found and
  fixed from this: the planner now tolerates the specific "`tool_name` nested inside
  `tool_arguments`" shape (still validated against the real tool catalog, never trusted
  blindly) — covered by a new regression test.
- **Limitations, reported honestly**: only `plan_and_execute`'s strategy-level control
  flow has dedicated unit tests; `react.py`, `planner_executor_verifier.py`,
  `orchestrator.py`, `workflows.py`, `sdk.py`, and the CLI's `agent` subcommands have no
  dedicated unit tests of their own (though they were exercised via the real live runs
  above, and the lower-level modules they all depend on — planner, scheduler, grounding,
  budget, checkpoint — are unit-tested). The GitHub-issue reference workflow was not
  demonstrated live this session. Full detail in `docs/AGENT_ENGINE.md`.

**Infra introduced**: PostgreSQL (checkpoint state + event log — reused by Phase 5's OTel
Demo persistence and Phase 8's memory records; no new store added either phase).

### Phase 5 — OTel Demo reference application

**Scope** (expanded from the original one-paragraph sketch — see the reordering note
below): stand up the real OpenTelemetry Demo, pinned to a specific upstream revision,
via its own unmodified docker-compose files (`scripts/otel_demo.sh`). Build real,
read-only tool integrations against its actual observability backends — Jaeger
(traces), Prometheus (metrics), OpenSearch (logs) — registered through Phase 2's
universal tool registry, confirmed against the running demo, not assumed (per
`docs/DATA_SOURCES.md`'s standing commitment): `search_traces`, `get_trace`,
`query_metrics`, `get_service_health`, `get_service_dependencies`, `query_logs`,
`search_source_code` (over the pinned checkout). `search_documentation` is the
existing Phase 2 `knowledge_retrieval` tool, not a duplicate. A controlled
fault-injection harness (`agentforge.scenarios`) using the demo's own `flagd`
feature-flag service — a safe, config-file-only "local environment change," never a
fork or source edit — with five golden scenarios (one per requested fault category:
latency, failed requests, resource pressure, configuration error, dependency
failure), each recording real experiment metadata (baseline/observed telemetry,
activation/restoration status). An investigation agent — reusing Phase 4's engine and
Phase 8's memory unchanged, not a new strategy — that combines all of the above plus
`retrieve_similar_incidents` (Phase 8's episodic memory) and must finish with
`generate_incident_report`, which rejects an evidence-free report
(`IncidentReportRejectedError`). An approval-gated `github_issue_create` tool, hard-
pinned to one operator-authorized test repository, never autonomous. The "minimal
tool-using agent" half of this phase's original scope is superseded by Phase 4's real
engine/SDK — an investigation runs through `agentforge agent run-workflow incident` /
`agentforge scenarios run`, not a bespoke demo-only loop. This phase absorbs
*building* the fault-injection harness and golden scenarios that Phase 10 was
originally going to build from scratch — Phase 10 now only adds scoring/regression-
tracking on top of these same scenarios (see that phase's updated scope below).

**Exit criteria — met, with real numbers**:
- OTel Demo (pinned tag `3.1.0`) reachable locally via `scripts/otel_demo.sh up`
  (`compose.yaml` + `compose.observability.yaml`, no `compose.full.yaml` — Kafka/
  accounting/fraud-detection aren't needed by any tool this phase builds).
- Real backends confirmed from the pinned checkout's own config, resolving
  `docs/DATA_SOURCES.md`'s "not verified" log-backend row: Jaeger v2 (traces,
  `jaeger_query` extension), Prometheus (metrics, OTLP receiver), OpenSearch (logs,
  index `otel-logs-*`).
- All 6 contract tests in `tests/integration/test_otel_demo_live.py` passed against
  the real running demo. All 5 golden scenarios' fault injection confirmed working
  end to end (inject → investigate → restore → record) against real flagd; 3 of the
  5 categories also produced a complete real investigation via real local Ollama
  (`llama3.2:3b`) with real `FaultInjectionRecord`s and real gathered evidence —
  captured, including the honest shortfalls, in `docs/OTEL_DEMO.md`'s "Real live
  verification" section.
- Real bugs found and fixed via this live testing (full detail in
  `docs/OTEL_DEMO.md`): a `FaultInjector.restore` bug where the flag's original
  variant was re-read from the file *after* `activate` had already overwritten it
  (caught by a unit test before this ever reached live infra); Jaeger/OpenSearch/
  flagd actually publish on random ephemeral host ports, not the fixed ports
  originally assumed; `get_service_dependencies` sent the wrong Jaeger API
  parameters; the `span_metrics` connector's real metric names are prefixed
  (`traces_span_metrics_*`), not the bare names assumed; a confirmation race
  condition and a missing-rollback-on-failure gap in `FaultInjector`, both only
  observable against real flagd timing; two scenarios needed per-flag activation
  values the harness hadn't modeled at all. A second real `StructuredPlanner` quirk
  against `llama3.2:3b` (naming a step after its own tool and leaving `tool_name`
  null) was also found and fixed with a tested fallback.
- Reported token/cost/latency for each investigation comes from Phase 3's Model
  Gateway's actual response data, not an estimate. The local model's own planning
  reliability is reported honestly as a real, load-bearing limitation of this
  reference setup, not glossed over.

**Infra introduced**: OTel Demo (its own docker-compose, pinned, unforked — see
`docs/OTEL_DEMO.md`); PostgreSQL/Qdrant already introduced in Phases 4/7 (no new
store this phase).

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

### Phase 8 — Memory & context management

**Scope**: A standalone memory subsystem — interfaces independent of any specific agent
strategy or model provider (`core.protocols.MemoryStore`, a generic CRUD+query
protocol). Five memory kinds behind one uniform `MemoryRecord` shape (provenance via
`source_refs`, timestamps, `confidence`, task/session/tenant scope, `version`,
contradiction chain via `supersedes_record_id`): working (active task scratch),
session (conversation history), episodic (completed-investigation summaries),
semantic (validated persistent facts), and procedural (reusable successful
workflows). `MemoryWritePolicy` — the anti-hallucination gate: a semantic/procedural
write with no `source_refs` or below-threshold `confidence` is rejected outright, so an
unverified model assertion is never silently promoted to a persistent fact. Recency
decay + relevance (cosine similarity) scoring, two-tier (exact-hash + cosine)
deduplication, kind-specific expiration defaults, and contradiction handling (a
near-duplicate-but-different fact supersedes the prior one rather than silently
overwriting it — both kept, inspectable). `ContextAssembler` — a multi-source,
token-budgeted, deterministic-priority assembler combining system instructions,
current task, conversation history, retrieved knowledge, relevant memories, tool
definitions, and selected prior tool results, with redundancy removal and opt-in
selective summarization that preserves original citations through compression. Task
and tenant isolation enforced inside the store itself (`get`/`delete`/`query` never
cross a tenant boundary), secret redaction on every write (structured-metadata key
scan + a best-effort free-text secret-shape scan), and `agentforge memory
{write,query,list,inspect,delete,stats}` CLI commands — `delete` is the first
destructive CLI command in the codebase, dry-run by default. A self-contained
multi-session evaluation harness (`memory/eval.py`) comparing memory-enabled runs
against a conversation-history-only baseline, plus a poisoned-memory variant
measuring incorrect-memory influence.

**Exit criteria — met, with real numbers**:
- 72 new unit tests under `tests/unit/memory/` (550 total project-wide): store CRUD +
  tenant/kind/confidence/expiry filtering, recency/relevance/dedup scoring, expiration
  policy, redaction (structured keys + free-text secret shapes), the write-policy gate
  (acceptance, rejection for no-evidence and low-confidence, kind-exemption for
  working/session/episodic), each of the five kind-specific wrappers (including
  semantic memory's exact-duplicate no-op and contradiction-supersede paths), the
  context assembler (inclusion, cross-section dedup, budget-driven dropping,
  never-drop system/task, selective summarization with citation preservation), and
  task/tenant isolation proven through `MemoryManager`'s real kind APIs, not just the
  raw store.
- `ruff check`/`format --check` and `mypy --strict` clean.
- 3 new integration tests, all run for real this phase: `PostgresMemoryStore` (real
  compose Postgres, port 5434) round-tripping a record with tenant-mismatch rejection;
  real Qdrant-backed (`agentforge_memory` collection, port 6333) semantic-memory
  similarity search correctly ranking a relevant fact above an unrelated one and never
  crossing tenant boundaries; the multi-session evaluation harness run for real against
  the real local Ollama server (`llama3.2:3b`).
- **Real evaluation results** (both fixture scenarios, run for real against local
  Ollama — full detail in `docs/MEMORY.md`): the **baseline** (conversation-history-only)
  condition correctly failed both scenarios (`recall_hit=False`, `task_success=False` —
  the model had no way to know the distilled fact); the **memory-enabled** condition
  correctly succeeded both (`recall_hit=True`, `task_success=True`, using real
  `SemanticMemory.query()` results assembled into context); the **poisoned** condition
  always retrieved the planted wrong fact (`recall_hit=True`, by design — it was
  deliberately planted), but the model's actual susceptibility to it
  (`incorrect_influence`) varied run to run — reported as the real, non-deterministic
  finding it is, not forced to a clean "poisoning always works" story. Memory-enabled
  context token usage was consistently higher than baseline's (expected — baseline has
  nothing to assemble beyond system+task) but still well within budget.
- **Two real bugs found and fixed via live testing, not just unit tests**:
  1. Deleting a record through the raw `MemoryStore` alone left an orphaned vector
     behind in the Qdrant similarity index (harmless — `query()` always re-checks the
     store and silently drops anything no longer there — but a real resource leak).
     Fixed with `MemoryManager.delete()`, which cleans up both; verified live by
     deleting a real record via the CLI and directly confirming the Qdrant point was
     gone. The orphan from before the fix was found and cleaned up by hand.
  2. The evaluation harness's second fixture scenario used too-brittle a keyword
     check (`"timeout_ms"`, an exact token the model's natural phrasing — "set too low
     (currently set to 200ms)" — never produces) that marked a genuinely correct,
     memory-grounded answer as a failure. Fixed by switching to a keyword that's both
     fact-specific and robust to real phrasing variance (`"200"`, the distinctive
     config value), re-verified for real afterward.
- Layering: `memory` depends only on `core` plus two already-established categories of
  narrow, generic-utility exception (the tokenizer/embedding-provider reuse
  `retrieval` already relies on, now named explicitly in `ARCHITECTURE.md` Section 3,
  rather than left as a single undocumented exception). `agents.AgentDependencies`
  gained one new optional field (`memory: MemoryWriter | None`, a narrow protocol
  shaped to match `MemoryManager.write_episodic_summary` exactly — the same
  `ToolCatalog`/`ToolExecutorProtocol` pattern — so `agents` never imports
  `agentforge.memory`'s concrete module); `AgentOrchestrator` writes an episodic
  summary on task completion when it's set, but no strategy was rewired to read/write
  memory itself, matching the request's "independent of specific agent strategies."
- **Limitations, reported honestly**: this evaluation harness is a small, self-contained
  comparison (two fixture scenarios), not the general cross-cutting Evaluation Harness
  (still Phase 10's `GoldenScenario`/fault-injection system). `incorrect_influence` is
  inherently a measure of model behavior, not a deterministic property of the system —
  it is reported as observed, not smoothed into a single clean claim.

**Infra introduced**: none new (reuses Phase 4's Postgres for the new `memory_records`
table, and Phase 7's Qdrant for the new, independently-schemaed `agentforge_memory`
collection — a separate identity from `agentforge_chunks`, not a shared one).

### Phase 9 — Observability

**Scope**: Real-time streaming of the structured `ExecutionEvent`s already being
checkpointed by Phase 4's `CheckpointStore` (append-only `agent_execution_events`),
fanned out via Redis pub/sub to SSE/WebSocket API clients. A run-replay capability (CLI
or minimal UI) that reconstructs a task's timeline from the checkpointed event log
alone.

**Exit criteria**: a client connected before a task starts sees step-level events live,
in order; replaying a completed task from stored events alone reproduces the same
timeline shown live. **Met, verified live** (see `docs/OBSERVABILITY.md`): a real
`httpx` SSE client connected before task start received both of a real ReAct run's
events, live and in order, from a real `uvicorn`-served `GET
/tasks/{task_id}/events/stream`; `agentforge agent replay <task_id>` reconstructed the
identical timeline from the checkpointed event log alone, with Redis never involved.

**Infra introduced**: Redis pub/sub — the first real use of Redis in this project; no
earlier phase under the current numbering introduced it (the original sketch assumed an
earlier "session memory" phase would, but that phase was absorbed into Phase 4 and never
added Redis — see the reordering note above).

### Phase 10 — Evaluation harness

**Scope** (narrowed — Phase 5 already built the golden scenarios and the
fault-injection harness that *manufactures* them; this phase no longer builds either):
score `agentforge.scenarios`' five golden scenarios' investigation runs for accuracy
(the agent's `IncidentReport` vs. the scenario's `expected_root_cause`), cost, and
latency (`EvaluationMetric.score(run, GoldenScenario) -> MetricResult`, both already
declared in `core.models`/`core.protocols`/`ARCHITECTURE.md` Section 2 as Phase 0
stubs). Regression tracking across runs over time, stored in Postgres. May add further
golden scenarios beyond Phase 5's five if that phase's coverage turns out too narrow,
but extending the existing `agentforge.scenarios.definitions` list, not a second
fault-injection mechanism.

**Exit criteria**: running the full scenario set produces a scored report with real
numbers, stored for future regression comparison — no number in that report is
asserted before this phase actually runs it. **Met, verified live**: `agentforge
evaluate run-scenarios --model-id llama3.2:3b` ran the full 5-scenario batch against
real OTel Demo infra end to end without crashing (a per-scenario `AgentForgeError`/
`TimeoutError` guard was added so one scenario's known failure mode doesn't lose the
rest of the batch's results) and produced real scored `MetricResult`s for every
scenario. The honest result of that real run: 0 of 5 scenarios succeeded with
`llama3.2:3b` alone — two hit the already-documented planner-reliability issue (an
unresolvable `tool_name`), two completed but scored `affected_service_match=0.0`, and
one hit a `TimeoutError` during planning. This is consistent with, not a new instance
of, the `llama3.2:3b` limitations already documented in `docs/OTEL_DEMO.md` — reported
here plainly rather than retried until a cleaner number appeared. A real hosted-tier
comparison run is what Phase 11's experiment sweep below actually needs.

**Infra introduced**: none new.

### Phase 11 — Adaptive budget-aware execution (research contribution)

**Scope**: The `BudgetController` interface (declared since Phase 0, unimplemented until
now) gets a real implementation that allocates/reallocates token/$/time budget across
plan steps based on estimated step value and remaining budget, choosing model tier
(Phase 3's gateway) and retrieval depth (Phase 7's hybrid retrieval) accordingly. Full
experimental design in `RESEARCH_PLAN.md`.

**Status**: implementation complete, unit-tested, `make check` clean; the real empirical
comparison has **not** run yet. `core.protocols.BudgetController` gained `should_verify`/
`should_stop` alongside `allocate`/`record_spend` (and `allocate` itself gained a `state`
parameter beyond the original `task`/`step`, since the heuristic/learned policies need
live evidence/failure state to decide, not just the static task); `agents.strategies.
plan_and_execute`/`planner_executor_verifier` call these hooks additively (`deps.
budget_controller=None` reproduces every pre-Phase-11 behavior exactly — itself one of
the research design's baselines). Three real policy families exist:
`evaluation.policies.fixed.{FixedCheapPolicy, FixedExpensivePolicy, FixedEvenSplitPolicy}`
(family 1, the static baselines — `FixedExpensivePolicy` is the frontier-model baseline),
`evaluation.policies.heuristic.HeuristicAdaptivePolicy` (family 2, with the four
requested ablation axes as constructor flags), and `evaluation.policies.learned.
LearnedRoutingPolicy` (family 3, scikit-learn logistic regression + isotonic
calibration, with an explicit `MIN_TRAINING_EXAMPLES` honesty check — given only 5
golden scenarios total, this is expected to degrade to the heuristic's own decisions in
practice, not a bug). `configs/models/registry.yaml` gained a real `tiers:` map (`cheap:
llama3.2:3b`, `mid: claude-haiku-5-5`, `capable: claude-opus-5-5`) and fixed a pre-existing
fictional placeholder model id (`gpt-6.2-astra` → `gpt-5.4-mini`) and incorrect
`claude-haiku-5-5` pricing, both found and corrected while wiring this phase.
`scripts/run_research_experiments.py` (dry-run by default; `--execute` makes real,
billed hosted-tier API calls) and `scripts/analyze_research_experiments.py` (bootstrap
CIs only where `n` supports them, Pareto frontier, paired per-scenario deltas, ablation
deltas, plots, `REPORT.md`) exist and were smoke-tested against synthetic data, but
have not yet been run against real infra for the actual research comparison.

**Exit criteria**: an empirical comparison, using Phase 10's harness, of adaptive budget
allocation against the fixed-budget baselines defined in `RESEARCH_PLAN.md`, on accuracy-
per-dollar and accuracy-per-second — reported as whatever the numbers actually say,
including a null or negative result if that's what happens. **Not yet met** — pending an
explicit go-ahead to spend real money on the hosted-tier sweep; see
`docs/RESEARCH_RESULTS.md` (not yet written) once that run happens.

**Infra introduced**: none new (hosted OpenAI/Anthropic API usage was already configured
for this session, not newly introduced by this phase).


### Phase 12 — Polished application & observability dashboard

**Scope**: a versioned FastAPI surface (`/v1/*`) over the existing engine, retrieval,
memory, tools, and evaluation subsystems — agent-task lifecycle (create, status,
events, cancel, approve, reject), event streaming, retrieval query, data-source
management, memory inspection, tool registry/invocation, benchmark execution, and
evaluation results — gated by a single static API-key auth mechanism (fails closed
with 503 if unconfigured, rather than opening up). A Next.js/TypeScript dashboard
covering 10 page concepts across 9 routes: an overview, an agent playground, a live
execution-graph view (React Flow, DAG colored by step status, live via SSE),
approval UI for `awaiting_approval` steps, a tool registry/invocation inspector, a
knowledge-base/data-source explorer, a retrieval-debugging page (side-by-side
strategy scores), a memory explorer, incident-investigation report rendering, and a
benchmark/model-usage/cost page. Docker Compose + Makefile wiring for both.

**Exit criteria**: `make check` clean for the backend; `npm run build`/`lint`/`test`
clean for the frontend; live verification against the real running
Postgres/Redis/Qdrant infra and a real local model, not simulated. **Met, verified
live**: every `/v1/*` route confirmed returning real (non-mocked) data via direct
`curl` checks; the frontend's SSR output confirmed correct (loading/error states
render, not a crash); a real incident-investigation task run through the new API
against real local `llama3.2:3b` surfaced a real, previously-unknown engine bug (see
`docs/progress-log.md`'s Phase 12 entry) — found and fixed during this live pass,
not left unaddressed. **Not met as a true visual walkthrough**: the planned
click-through of the rendered dashboard in a real browser did not happen (the Chrome
browser extension used for that was not connected in this environment) — stated
plainly rather than implied equivalent to the curl/SSR/test-based verification
actually performed.

**Infra introduced**: a Node 20+/Next.js toolchain (`frontend/`) and a new
`frontend` Docker Compose service; no new backend infra (reuses the existing
Postgres/Redis/Qdrant already introduced by earlier phases).
