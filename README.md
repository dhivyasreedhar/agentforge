# AgentForge

A model-agnostic framework for building, running, and evaluating autonomous LLM
agents. Its reference application is autonomous engineering-incident investigation
against the [OpenTelemetry Demo](https://github.com/open-telemetry/opentelemetry-demo).
Its original research contribution is **adaptive, budget-aware agent execution**.

**Status: Phase 5 (Embeddings & Hybrid RAG) done.** No agent, no LLM model calls exist
yet. What exists today: the project scaffold (Phase 0), a config-driven ingestion
pipeline (Phase 1) pulling real documents from five public sources, a chunking subsystem
(Phase 4) with five comparable strategies, and a retrieval infrastructure (Phase 5) —
embeddings, Qdrant indexing, and eight retrieval strategies (dense, sparse, hybrid,
filtered, reranked, parent-child, query decomposition, multi-hop) — turning those chunks
into a queryable, benchmarked knowledge base. See `docs/ROADMAP.md` for what each later
phase adds, and `docs/ARCHITECTURE.md` for the target design everything here builds
toward.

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

## Document processing & chunking (Phase 4)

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

## Retrieval knowledge base (Phase 5)

Embeds and indexes whatever Phase 4 already chunked, into Qdrant, then exposes eight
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
outside the repo; not vendored, unlike Phase 4's tokenizer, since they're 100MB+ each.

Unit tests use deterministic fake embedders (zero network, zero real models — see
`tests/fakes.py`); real-model tests are in `tests/integration/`, marked `integration`
and skipped by default.

## API

```bash
make run
curl localhost:8000/
curl localhost:8000/health
```

`/health` reports `"not_configured"` for any of Postgres/Qdrant/Redis you haven't set
a URL for, `"ok"`/`"unreachable"` for ones you have — see `.env.example`. Qdrant is now
genuinely used (Phase 5's `kb` commands); Postgres/Redis remain unqueried by any code so
far.

## Optional local infrastructure

```bash
make compose-up    # postgres, qdrant, redis — none required yet
make compose-down
```

Container image tags are pinned (see `docker-compose.yml`, `Dockerfile`) and should
be bumped deliberately, not left floating on `latest`.

## Project layout

```
src/agentforge/
├── core/            # value objects, typed Protocol interfaces, errors, config, logging, health — implemented
├── api/             # FastAPI app (health/info only this phase) — implemented
├── cli.py           # minimal CLI (version, healthcheck, ingest, chunks, kb) — implemented
├── ingestion/       # connectors, parsers, pipeline, manifests/checkpoints/reports — implemented (Phase 1)
│   ├── chunking/    # 5 chunking strategies, tokenizer, pipeline, analysis — implemented (Phase 4)
│   └── embedding/   # providers, cache, indexer, Qdrant schema — implemented (Phase 5)
├── retrieval/       # 8 retrieval strategies, context assembler, evaluation — implemented (Phase 5)
├── agents/          # planning, orchestration, budget control — empty until Phase 2/6/11
├── memory/          # episodic/semantic/session memory — empty until Phase 3/7
├── tools/           # tool registry interfaces — empty until Phase 2/3
├── models/          # model provider gateway — empty until Phase 2/8
├── evaluation/      # golden-scenario evaluation harness — empty until Phase 10
├── observability/   # event streaming, self-instrumentation — empty until Phase 9
└── integrations/    # OTel Demo tool adapters — empty until Phase 2
```

"Empty until Phase N" packages contain only a docstring naming their future
responsibility — no placeholder classes or unused abstractions.

## Documentation

- `docs/ARCHITECTURE.md` — target system architecture
- `docs/DATA_FLOW.md` — ingestion and investigation data flow, with diagrams
- `docs/ROADMAP.md` — phase-by-phase plan and status
- `docs/RESEARCH_PLAN.md` — the adaptive budget-aware execution research contribution
- `docs/DATA_SOURCES.md` — every data source used (Phase 1's ingestion sources, verified;
  the eventual investigation agent's telemetry sources, design-only)
- `docs/CHUNKING_ANALYSIS.md` — Phase 4's real chunking-strategy comparison, limitations,
  and tradeoffs
- `docs/RETRIEVAL_ANALYSIS.md` — Phase 5's real retrieval benchmark results, bugs found
  and fixed, and tradeoffs
- `docs/adr/` — architecture decision records
- `docs/progress-log.md` — dated, append-only record of what's actually been done

## License

MIT.
