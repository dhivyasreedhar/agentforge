# AgentForge

A model-agnostic framework for building, running, and evaluating autonomous LLM
agents. Its reference application is autonomous engineering-incident investigation
against the [OpenTelemetry Demo](https://github.com/open-telemetry/opentelemetry-demo).
Its original research contribution is **adaptive, budget-aware agent execution**.

**Status: Phase 1 (Data Ingestion Pipeline) done.** No agent, no retrieval/embeddings,
no model calls exist yet. What exists today: the project scaffold (Phase 0) and a
config-driven ingestion pipeline (Phase 1) that pulls real documents from five public
sources into normalized, deduplicated, incrementally-synced local storage. See
`docs/ROADMAP.md` for what each later phase adds, and `docs/ARCHITECTURE.md` for the
target design everything here builds toward.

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

## API

```bash
make run
curl localhost:8000/
curl localhost:8000/health
```

`/health` reports `"not_configured"` for any of Postgres/Qdrant/Redis you haven't set
a URL for, `"ok"`/`"unreachable"` for ones you have — see `.env.example`. These
services are genuinely optional in this phase: nothing in the codebase queries them
yet.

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
├── cli.py           # minimal CLI (version, healthcheck, ingest) — implemented
├── ingestion/       # connectors, parsers, pipeline, manifests/checkpoints/reports — implemented (Phase 1)
├── agents/          # planning, orchestration, budget control — empty until Phase 2/5/10
├── retrieval/       # hybrid dense+lexical retrieval — empty until Phase 4
├── memory/          # episodic/semantic/session memory — empty until Phase 3/6
├── tools/           # tool registry interfaces — empty until Phase 2/3
├── models/          # model provider gateway — empty until Phase 2/7
├── evaluation/      # golden-scenario evaluation harness — empty until Phase 9
├── observability/   # event streaming, self-instrumentation — empty until Phase 8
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
- `docs/adr/` — architecture decision records
- `docs/progress-log.md` — dated, append-only record of what's actually been done

## License

MIT.
