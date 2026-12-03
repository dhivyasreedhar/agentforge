# AgentForge

A model-agnostic framework for building, running, and evaluating autonomous LLM
agents. Its reference application is autonomous engineering-incident investigation
against the [OpenTelemetry Demo](https://github.com/open-telemetry/opentelemetry-demo).
Its original research contribution is **adaptive, budget-aware agent execution**.

**Status: Phases 0–10 and 12 done** — Phase 11's implementation is done but its
empirical comparison hasn't been run yet (see `docs/ROADMAP.md` for the current
phase table and why the numbering isn't sequential by name). A real multi-step agent loop exists (Phase 4): three interchangeable
execution strategies, DAG planning with explicit dependencies, budgets, Postgres
checkpointing/resume, human approval for writes, and a CLI/SDK — plus a standalone
memory subsystem (Phase 8): five memory kinds with provenance/confidence/versioning, an
anti-hallucination write-policy gate, and a multi-source, token-budgeted context
assembler — plus the reference application itself (Phase 5): the real OTel Demo
(pinned revision), real Jaeger/Prometheus/OpenSearch tool adapters, a fault-injection
harness with five golden scenarios, and an investigation agent that must finish with
an evidence-backed `IncidentReport`. What exists today: the project scaffold (Phase 0),
a config-driven ingestion pipeline (Phase 1) pulling real documents from five public
sources, a reusable asynchronous tool execution engine (Phase 2) with five adapter
kinds and real integrations, a provider-independent model inference gateway (Phase 3)
with real OpenAI/Anthropic/local-model adapters, the agent reasoning/execution engine
(Phase 4), the OTel Demo reference application (Phase 5), a chunking subsystem
(Phase 6) with five comparable strategies, a retrieval infrastructure (Phase 7) —
embeddings, Qdrant indexing, and eight retrieval strategies (dense, sparse, hybrid,
filtered, reranked, parent-child, query decomposition, multi-hop) — turning those
chunks into a queryable, benchmarked knowledge base, and the memory & context
management subsystem (Phase 8). See `docs/ROADMAP.md` for what each later phase adds,
and `docs/ARCHITECTURE.md` for the target design everything here builds toward.

## Setup

Requires [`uv`](https://docs.astral.sh/uv/) and Python 3.12 (uv will fetch 3.12 for
you if it isn't already installed — see `.python-version`).

```bash
uv sync
cp .env.example .env   # optional — every setting has a default
```

## Commands

| Command | Does |
|---|---|
| `make install` | `uv sync` |
| `make lint` | `ruff check` |
| `make format` | `ruff format` (writes) |
| `make format-check` | `ruff format --check` (no writes — what CI runs) |
| `make typecheck` | `mypy --strict src` |
| `make test` | `pytest` (integration-marked tests skipped by default) |
| `make check` | lint + format-check + typecheck + test |
| `make run` | run the API locally with `uvicorn --reload` |
| `make cli ARGS="version"` | run the CLI, e.g. `make cli ARGS="healthcheck"` |
| `make precommit-install` | install git pre-commit hooks |
| `make compose-up` / `make compose-down` | start/stop optional local infra (Postgres/Qdrant/Redis) |
| `make frontend-install` | `npm install` in `frontend/` |
| `make run-frontend` | run the dashboard locally with `next dev` |
| `make frontend-lint` / `make frontend-test` / `make frontend-build` | ESLint / Vitest smoke tests / production build |

Equivalently, without `make`: `uv run pytest`, `uv run mypy src`,
`uv run agentforge version`, `uv run uvicorn agentforge.api.app:app --reload`, etc.

## CLI

```bash
uv run agentforge version
uv run agentforge healthcheck   # config + optional-infra reachability, as JSON
```

## Data ingestion (Phase 1)

Config-driven ingestion from five real, license-verified sources (see
`docs/DATA_SOURCES.md` for what was verified and why, and `configs/ingestion/sources.yaml`
for the exact subset definitions — each one deliberately small and reproducible, never a
full clone of a large repo).

```bash
uv run agentforge ingest list-sources                       # what's configured
uv run agentforge ingest run otel-io-concepts                # ingest one source
uv run agentforge ingest run --all                            # ingest every source
uv run agentforge ingest stats otel-io-concepts               # manifest + last-run report
```

Running `ingest run` twice in a row is the fastest way to see incremental sync working:
the second run reports `items_parsed: 0` and `items_skipped_unchanged` equal to the
first run's document count, with the two GitHub-API-backed sources making zero HTTP
requests at all (their change tokens are checked before any fetch).

Set `GITHUB_TOKEN` in `.env` to raise GitHub's unauthenticated 60-requests/hour API
limit if you hit it (see `.env.example`); it's optional — nothing below that limit
needs it, per the actual run recorded in `docs/progress-log.md`.

Downloaded/processed output lives under `data/raw/<source>/` and
`data/processed/<source>/` respectively — both gitignored; nothing ingestion produces
is ever committed.

Integration tests that hit the live sources for real are in `tests/integration/` and
are skipped by default (`pytest -m "not integration"`, the default — see
`pyproject.toml`); run them explicitly with `uv run pytest -m integration`.

## Tool execution framework (Phase 2)

A reusable, typed, async engine for registering and invoking tools of any kind —
Python functions, REST endpoints, OpenAPI specs, MCP servers, read-only database
queries — with permission enforcement, approval for write operations, idempotency,
retries/timeouts/backoff, and explicit `$ref`-based (never fabricated) dependencies
between tool calls. See `docs/TOOLS.md` for the full design and how to register a new
tool, and `docs/ROADMAP.md`'s Phase 2 entry for real test/bug numbers.

```bash
uv run agentforge tools list                               # every registered tool
uv run agentforge tools inspect github_repository_search   # one tool's full schema
uv run agentforge tools run github_repository_search --args '{"q": "opentelemetry"}'
```

Seven real integrations ship out of the box: knowledge retrieval (wraps the Phase 7
retrieval stack below), GitHub repository search/issue retrieval/commit+diff retrieval,
a read-only Postgres query tool, local source-code search, and local structured log
queries. Unit tests use fakes and `httpx.MockTransport` (plus a vendored real OpenAPI
spec snapshot); real integration tests (live GitHub API, a real local Postgres, a real
local MCP stdio server) are in `tests/integration/`, marked `integration` and skipped
by default.

## Model inference gateway (Phase 3)

A provider-independent `ModelProvider` interface — chat completion, structured output,
tool calling, streaming, usage accounting, capability discovery — with real adapters
for OpenAI, Anthropic, and local/OpenAI-compatible servers (e.g. Ollama), a config-driven
model capability registry, cost accounting against configurable pricing, context-window
checks, retries/timeouts/rate-limit handling, a simple (non-adaptive) routing/fallback
baseline, and opt-in response caching. See `docs/MODEL_PROVIDERS.md` for the full design
and how to add a provider, and `docs/MODEL_COMPARISON.md` for real comparison-task
results and honesty caveats.

```bash
uv run agentforge models list                                    # every configured model
uv run agentforge models inspect llama3.2:3b                      # one model's capabilities
uv run agentforge models run llama3.2:3b "hello" --max-tokens 20
uv run agentforge models run llama3.2:3b "count to 5" --stream
uv run agentforge models compare --models llama3.2:3b             # reproducible comparison tasks
```

Verified live this session against a real local Ollama server (`llama3.2:3b`): chat,
streaming, structured output, and the full comparison-task suite. No
`OPENAI_API_KEY`/`ANTHROPIC_API_KEY` was configured, so those two adapters are real,
unit-tested (mocked) implementations that have **not** been exercised against a live
authenticated call this session — stated plainly, not claimed otherwise. Model
identifiers and pricing live entirely in `configs/models/registry.yaml`, never
hardcoded in adapter code.

## Agent reasoning & execution engine (Phase 4)

A standalone agent orchestration engine integrating Phase 2's tools and Phase 3's model
gateway — three interchangeable strategies (ReAct-style iterative tool use,
Plan-and-Execute with one bounded replan, Planner-Executor-Verifier with
verifier-gated replanning), explicit-dependency DAG plans, `$ref`-based step-to-step
data flow with the same anti-fabrication guarantee as Phase 2's tool `$ref`s, fixed
execution budgets, Postgres checkpointing/resume, cooperative cancellation, and human
approval for write actions (reusing Phase 2's existing approval mechanism). Three
reference workflows ship out of the box: technical docs investigation, GitHub issue
investigation, and multi-source engineering Q&A.

```bash
make compose-up
export DATABASE_URL=postgresql://agentforge:agentforge@localhost:5434/agentforge
uv run agentforge agent run --goal "..." --model-id llama3.2:3b --strategy react
uv run agentforge agent run-workflow docs-investigation --question "..." --model-id llama3.2:3b
uv run agentforge agent status <task_id>
uv run agentforge agent resume <task_id>
uv run agentforge agent events <task_id>   # raw ExecutionEvent log, Phase 4
uv run agentforge agent replay <task_id>   # same log, rendered as a timeline, Phase 9
```

`--budget-policy {none,fixed-cheap,fixed-expensive,fixed-even,heuristic,learned}`
(Phase 11, default `none`) selects an adaptive `BudgetController` for `agent run`/
`agent run-workflow` — `none` reproduces every strategy's pre-Phase-11 behavior
exactly. See `docs/RESEARCH_PLAN.md`.

Verified live against real local infra (Postgres checkpointing, Qdrant-backed
`knowledge_retrieval`, local Ollama `llama3.2:3b`): a task runs to a clean terminal
status with real budget accounting, no crashes. A real, reproducible finding from that
testing: `llama3.2:3b`'s tool-calling and structured-output `tool_name` field are both
unreliable for this small local model (consistent with Phase 3's documented finding) —
the engine's `PlanningError` anti-fabrication guard correctly rejects what it can't
verify rather than guessing.

## Document processing & chunking (Phase 6)

Chunks whatever Phase 1 already ingested — no network involved. Five strategies,
comparable side-by-side; see `docs/CHUNKING_ANALYSIS.md` for real results, observed
differences, and limitations.

```bash
uv run agentforge chunks list-strategies
uv run agentforge chunks run otel-io-concepts --compare    # every applicable strategy
uv run agentforge chunks run otel-io-concepts --strategy heading_aware
uv run agentforge chunks analyze                            # stats across every run found
```

Chunk output lives at `data/processed/<source>/chunks/<strategy>/chunks.jsonl`
(gitignored, same convention as `documents.jsonl`). Token counting uses a locally
vendored `cl100k_base` vocabulary (`src/agentforge/ingestion/chunking/data/`,
~1.6MB, committed) — chunking never needs network access, including in CI; see
`tests/fixtures/sample_corpus/` and `tests/unit/ingestion/test_sample_corpus_chunking.py`
for the no-network fixture corpus and end-to-end test this enables.

## Retrieval knowledge base (Phase 7)

Embeds and indexes whatever Phase 6 already chunked, into Qdrant, then exposes eight
retrieval strategies plus a benchmark against a hand-verified query set. See
`docs/RETRIEVAL_ANALYSIS.md` for real benchmark numbers, tradeoffs, and limitations.

```bash
make compose-up                           # starts Qdrant (and postgres/redis) locally
export QDRANT_URL=http://localhost:6333
uv run agentforge kb index --all           # embed + index every ingested source
uv run agentforge kb query otel-io-concepts "What is sampling?" --strategy hybrid --k 5
uv run agentforge kb benchmark --k 5       # Recall@K/MRR/nDCG across all strategies
```

Omit `QDRANT_URL` and pass `--qdrant-path /some/local/dir` to any `kb` command instead,
to run against an embedded-local Qdrant store with no server at all. Embedding models
(`fastembed`, ONNX-based — no `torch`) download to `~/.cache/huggingface` on first use,
outside the repo; not vendored, unlike Phase 6's tokenizer, since they're 100MB+ each.

Unit tests use deterministic fake embedders (zero network, zero real models — see
`tests/fakes.py`); real-model tests are in `tests/integration/`, marked `integration`
and skipped by default.

## Memory & context management (Phase 8)

Five memory kinds behind one generic, swappable `MemoryStore` protocol — working,
session, episodic, semantic, procedural — sharing a uniform `MemoryRecord` shape
(provenance, timestamps, confidence, task/session/tenant scope, version,
contradiction chain). `MemoryWritePolicy` is the anti-hallucination gate: a
semantic/procedural write with no real evidence (`source_refs`) or low confidence is
rejected outright, never silently promoted to a persistent fact. Recency+relevance
scoring, two-tier deduplication, expiration, and contradiction handling (supersede, not
overwrite) for semantic recall. `ContextAssembler` combines system instructions, task,
history, retrieved knowledge, memories, tool definitions, and tool results under one
deterministic, token-budgeted priority order, with redundancy removal and
citation-preserving selective summarization. Task/tenant isolation is enforced inside
the store itself.

```bash
export QDRANT_URL=http://localhost:6333
uv run agentforge memory write semantic --content "..." --confidence 0.9 --source-refs tool:x
uv run agentforge memory query semantic "..." --k 5
uv run agentforge memory stats
uv run agentforge memory delete <record_id> --yes   # dry-run unless --yes
```

A self-contained multi-session evaluation harness (`agentforge.memory.eval`) compares
memory-enabled runs against a conversation-history-only baseline, plus a
poisoned-memory variant measuring incorrect-memory influence — run for real against
local Ollama; see `docs/MEMORY.md` for the real results and methodology.

## OTel Demo reference application (Phase 5)

The real OpenTelemetry Demo, pinned to upstream tag `3.1.0`, stood up via its own
unmodified docker-compose files — never forked. Real tool adapters against its real
backends: Jaeger (traces), Prometheus (metrics, incl. derived RED-metric service
health), OpenSearch (logs), plus the pinned source checkout. A fault-injection harness
(`agentforge.scenarios`) toggles the demo's own `flagd` feature flags — a safe,
config-file-only local change, never a source/image edit — across five golden
scenarios (one per fault category: latency, failed requests, resource pressure,
configuration error, dependency failure), recording real experiment metadata
(baseline/observed telemetry, restoration status). The investigation agent reuses
Phase 4's engine and Phase 8's memory unchanged and must finish with an
evidence-backed `IncidentReport` — a report with no supporting observations is
rejected outright. The only write-level tool, `github_issue_create`, is
approval-gated and hardcoded to one operator-authorized test repository; there is no
remediation tool of any kind.

```bash
./scripts/otel_demo.sh up
uv run agentforge scenarios list
uv run agentforge scenarios run failed-requests-cart-failure --model-id llama3.2:3b
uv run agentforge agent run-workflow incident --symptom "..." --model-id llama3.2:3b
./scripts/otel_demo.sh down
```

See `docs/OTEL_DEMO.md` for the full writeup, including real resource usage and
end-to-end investigation results.

## Observability (Phase 9)

Real-time streaming of every checkpointed `ExecutionEvent` via Redis pub/sub (one
channel per `task_id`), an SSE endpoint for live clients, and a run-replay command
that reconstructs a task's timeline from the checkpointed event log alone — no Redis
involved in replay.

```bash
make compose-up
export REDIS_URL=redis://localhost:6379/0
curl -N localhost:8000/tasks/<task_id>/events/stream   # SSE, while a task is running
uv run agentforge agent replay <task_id>
```

See `docs/OBSERVABILITY.md` for live-verified results and known limitations (no
buffering for late subscribers, no SSE auth).

## Evaluation harness (Phase 10) & adaptive budget-aware execution (Phase 11)

Deterministic, never-LLM-judged scoring (`AffectedServiceMatch`,
`RootCauseKeywordMatch`, `Cost`, `Latency`) over Phase 5's 5 golden scenarios, with
Postgres regression tracking. Phase 11 — this project's primary research
contribution — gives the `BudgetController` interface (declared since Phase 0) a real
implementation: three policy families (static fixed baselines, a rule-based adaptive
heuristic with four independently-ablatable decisions, and a scikit-learn
logistic-regression-plus-isotonic-calibration learned policy) that route each plan
step's model tier and retrieval depth, decide whether verification is worth its cost,
and decide when to stop early — all additive and optional (`--budget-policy none`,
the default, reproduces every strategy's exact pre-Phase-11 behavior).

```bash
make compose-up
export DATABASE_URL=postgresql://agentforge:agentforge@localhost:5434/agentforge
uv run agentforge evaluate run-scenarios --model-id llama3.2:3b
uv run agentforge agent run --goal "..." --model-id llama3.2:3b --budget-policy heuristic
uv run python scripts/run_research_experiments.py              # dry run: prints the plan only
uv run python scripts/run_research_experiments.py --execute     # real, billed hosted-tier calls
uv run python scripts/analyze_research_experiments.py experiments/<run_id>/raw_results.jsonl
```

Full experimental design, evaluation-set composition, and honesty commitments in
`docs/RESEARCH_PLAN.md`; real results in `docs/RESEARCH_RESULTS.md` once the sweep
has actually run.

## API

```bash
make run
curl localhost:8000/
curl localhost:8000/health
```

`/health` reports `"not_configured"` for any of Postgres/Qdrant/Redis you haven't set
a URL for, `"ok"`/`"unreachable"` for ones you have — see `.env.example`. Qdrant is
genuinely used (Phase 7's `kb` commands), Postgres is genuinely used (Phase 2's
`postgres_query` tool, via `agentforge tools run postgres_list_tables`), and Redis is
genuinely used (Phase 9's event streaming) — though none of the three is queried by
the `/health` endpoint's own code path itself yet.

`/` and `/health` stay open; every `/v1/*` route (agent tasks, retrieval, data
sources, memory, tools, benchmarks, evaluations, models — see Phase 12 below) requires
`Authorization: Bearer <API_AUTH_TOKEN>`:

```bash
export API_AUTH_TOKEN=change-me
make run
curl -H "Authorization: Bearer change-me" localhost:8000/v1/models
```

An unconfigured `API_AUTH_TOKEN` makes every `/v1/*` route return `503`, never a
silent unauthenticated fallback.

## Dashboard (Phase 12)

A FastAPI `/v1/*` surface (`src/agentforge/api/v1/`) plus a Next.js/TypeScript
frontend (`frontend/`) for driving and observing agent runs without the CLI: an agent
playground, a live execution-graph view (React Flow, via SSE), a tool/knowledge-base/
retrieval/memory explorer, and benchmark/model-cost views — all backed by the real
functions documented above, never mocked or hardcoded data.

```bash
make compose-up                      # postgres, redis (qdrant optional — retrieval
                                      #   routes 503 without it, same as the CLI)
export API_AUTH_TOKEN=change-me
make run                             # API on :8000
make frontend-install                # first time only
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000 make run-frontend   # frontend on :3000
```

Open `http://localhost:3000`, paste the same token into the nav bar's "API token"
field (kept in the browser's `localStorage`, never baked into the build), and use the
Playground to launch a real investigation. Or via Docker Compose:

```bash
docker compose --profile infra up -d postgres redis
API_AUTH_TOKEN=change-me docker compose up --build app frontend
```

`make frontend-lint` / `make frontend-test` / `make frontend-build` run ESLint,
Vitest + React Testing Library smoke tests, and the production build, respectively.

**Known limitations, stated plainly rather than papered over**: there is no
`GET /v1/agent-tasks` list-all route, so the Overview page's "recent tasks" list is
per-browser (`localStorage`), not server-side; tool-invocation history is in-memory/
per-process only (no cross-task browsing); evaluation listing is scoped to the 5
fixed golden scenarios; there is no cross-task cost ledger, only each task's own real
`budget_spent`.

## Optional local infrastructure

```bash
make compose-up    # postgres, qdrant, redis — all optional; redis powers Phase 9's
                    #   live observability streaming when REDIS_URL is configured
make compose-down
```

Container image tags are pinned (see `docker-compose.yml`, `Dockerfile`) and should
be bumped deliberately, not left floating on `latest`. Postgres is mapped to host port
**5434**, not 5432 — real collisions with pre-existing native Postgres installs were
found on a development machine; see the comment in `docker-compose.yml`.

## Project layout

```
src/agentforge/
├── core/            # value objects, typed Protocol interfaces, errors, config, logging, health — implemented
├── api/             # FastAPI app; api/v1/* — versioned, API-key-authenticated
│                    #   dashboard backend (agent tasks, retrieval, data sources,
│                    #   memory, tools, benchmarks, evaluations, models) — implemented (Phase 12)
├── cli.py           # minimal CLI (version, healthcheck, ingest, chunks, kb, tools, models, agent, memory) — implemented
├── ingestion/       # connectors, parsers, pipeline, manifests/checkpoints/reports — implemented (Phase 1)
│   ├── chunking/    # 5 chunking strategies, tokenizer, pipeline, analysis — implemented (Phase 6)
│   └── embedding/   # providers, cache, indexer, Qdrant schema — implemented (Phase 7)
├── retrieval/       # 8 retrieval strategies, context assembler, evaluation — implemented (Phase 7)
├── tools/           # registry, executor, 5 adapter kinds (Python/REST/OpenAPI/MCP/DB) — implemented (Phase 2)
├── integrations/    # knowledge retrieval, GitHub, Postgres, source/log search tools,
│                    #   + otel_demo/ (Jaeger/Prometheus/OpenSearch tools) — implemented (Phases 2, 5)
├── scenarios/       # fault-injection harness, golden scenarios — implemented (Phase 5)
├── models/          # Model Gateway, capability registry, OpenAI/Anthropic/local adapters — implemented (Phase 3)
├── agents/          # planning, orchestration, budget control, 3 execution strategies — implemented (Phase 4)
├── memory/          # working/session/episodic/semantic/procedural, write policy, context assembler — implemented (Phase 8)
├── evaluation/      # scoring/regression over Phase 5's golden scenarios, real
│                    #   BudgetController policies (fixed/heuristic/learned) —
│                    #   implemented (Phases 10, 11)
└── observability/   # Redis pub/sub event streaming, run replay — implemented (Phase 9)

frontend/            # Next.js/TypeScript dashboard — overview, agent playground,
                      #   live execution graph (React Flow), tool/knowledge-base/
                      #   retrieval/memory explorers, benchmarks, model/cost
                      #   views — implemented (Phase 12)
```

Every package above is now implemented; none remain at the "docstring only, no code
yet" stage this note used to describe.

## Documentation

- `docs/ARCHITECTURE.md` — target system architecture
- `docs/DATA_FLOW.md` — ingestion and investigation data flow, with diagrams
- `docs/ROADMAP.md` — phase-by-phase plan and status
- `docs/RESEARCH_PLAN.md` — the adaptive budget-aware execution research contribution
- `docs/DATA_SOURCES.md` — every data source used (Phase 1's ingestion sources and
  Phase 5's OTel Demo telemetry sources, both verified)
- `docs/OTEL_DEMO.md` — Phase 5's OTel Demo reference application: pinned deployment,
  tool-to-backend mapping, the fault-injection harness and golden scenarios, real bugs
  found via live verification, and real end-to-end investigation results
- `docs/TOOLS.md` — Phase 2's tool execution framework: how to register a new tool, the
  `$ref` dependency mechanism, and the dependency graph's real (non-LLM) matching
- `docs/MODEL_PROVIDERS.md` — Phase 3's model inference gateway: how to add a new
  provider, pricing/cost ownership, and what was/wasn't verified live
- `docs/MODEL_COMPARISON.md` — Phase 3's real model-comparison results, hardware/
  throughput reporting, and the tool-calling-reliability finding
- `docs/CHUNKING_ANALYSIS.md` — Phase 6's real chunking-strategy comparison, limitations,
  and tradeoffs
- `docs/RETRIEVAL_ANALYSIS.md` — Phase 7's real retrieval benchmark results, bugs found
  and fixed, and tradeoffs
- `docs/AGENT_ENGINE.md` — Phase 4's agent engine: strategies, models, the `$ref`
  grounding convention, and honesty caveats on what was/wasn't verified live
- `docs/MEMORY.md` — Phase 8's memory subsystem: record shape, write policy,
  scoring/dedup/expiration, context assembly, isolation/redaction, and real evaluation
  results
- `docs/OBSERVABILITY.md` — Phase 9's real Redis pub/sub event streaming, the SSE
  endpoint, and run replay, with live-verified results and known limitations
- `docs/RESEARCH_RESULTS.md` — Phase 11's real experiment results, once the sweep has
  actually run (not written before then — see `docs/RESEARCH_PLAN.md`'s honesty
  commitments)
- `docs/adr/` — architecture decision records
- `docs/progress-log.md` — dated, append-only record of what's actually been done

## License

MIT.
