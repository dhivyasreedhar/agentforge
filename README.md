# AgentForge

A model-agnostic framework for building, running, and evaluating autonomous LLM
agents. Its reference application is autonomous engineering-incident investigation
against the [OpenTelemetry Demo](https://github.com/open-telemetry/opentelemetry-demo).
Its original research contribution is **adaptive, budget-aware agent execution**.

**Status: Phase 0 (Foundations).** No agent, no retrieval, no model calls exist yet.
What exists today is the project scaffold, typed core domain model, structured
logging, environment-based configuration, a minimal CLI, and a health-check API.
See `docs/ROADMAP.md` for what each later phase adds, and `docs/ARCHITECTURE.md` for
the target design everything here builds toward.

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
make compose-up    # postgres, qdrant, redis — none required for Phase 0
make compose-down
```

Container image tags are pinned (see `docker-compose.yml`, `Dockerfile`) and should
be bumped deliberately, not left floating on `latest`.

## Project layout

```
src/agentforge/
├── core/            # value objects, typed Protocol interfaces, errors, config, logging, health — implemented
├── api/             # FastAPI app (health/info only this phase) — implemented
├── cli.py           # minimal CLI — implemented
├── agents/          # planning, orchestration, budget control — empty until Phase 1/4/9
├── ingestion/       # document/trace/metric/log ingestion — empty until Phase 3
├── retrieval/       # hybrid dense+lexical retrieval — empty until Phase 3
├── memory/          # episodic/semantic/session memory — empty until Phase 2/5
├── tools/           # tool registry interfaces — empty until Phase 1/2
├── models/          # model provider gateway — empty until Phase 1/6
├── evaluation/      # golden-scenario evaluation harness — empty until Phase 8
├── observability/   # event streaming, self-instrumentation — empty until Phase 7
└── integrations/    # OTel Demo tool adapters — empty until Phase 1
```

"Empty until Phase N" packages contain only a docstring naming their future
responsibility — no placeholder classes or unused abstractions.

## Documentation

- `docs/ARCHITECTURE.md` — target system architecture
- `docs/DATA_FLOW.md` — ingestion and investigation data flow, with diagrams
- `docs/ROADMAP.md` — phase-by-phase plan and status
- `docs/RESEARCH_PLAN.md` — the adaptive budget-aware execution research contribution
- `docs/DATA_SOURCES.md` — what data the reference application actually uses
- `docs/adr/` — architecture decision records
- `docs/progress-log.md` — dated, append-only record of what's actually been done

## License

MIT.
