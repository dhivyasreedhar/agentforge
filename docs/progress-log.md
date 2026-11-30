# Progress Log

Dated, append-only. Each entry records what was actually done and what the test run
actually showed — not what was intended. See `docs/ROADMAP.md` for the phase plan.

## 2026-11-29 — Phase 0: Architecture documentation

Wrote `docs/ARCHITECTURE.md`, `docs/DATA_FLOW.md`, `docs/ROADMAP.md`,
`docs/RESEARCH_PLAN.md`, `docs/DATA_SOURCES.md`, `docs/adr/0001-architecture.md`. No
code. Repository was empty and not yet a git repository at this point.

## 2026-11-29 — Phase 0: Code scaffold

Initialized the repository as an installable Python project.

**Reconciliation**: the module list given for this scaffold (`core, agents, ingestion,
retrieval, memory, tools, models, evaluation, observability, integrations, api`) differs
from `ARCHITECTURE.md`'s original §3 tree (which separately named `planning`, `budget`,
`orchestration`, and had no `agents`/`integrations`). Resolved by amending
`ARCHITECTURE.md` §3 to match what was actually built: `agents` is where
planning/orchestration/budget-control logic will live; `integrations` is where concrete
OTel Demo tool adapters will live, with `tools` holding the registry/interface side.

**What was built**: `uv`-managed project pinned to Python 3.12 (uv already had
3.12.12 available locally; no download needed). `src/agentforge/core` implements the
value objects, `Protocol` interfaces, exception hierarchy, environment-based
`pydantic-settings` configuration, `structlog`-based structured logging, and
TCP-reachability-based health checks described in `ARCHITECTURE.md` Sections 2 and 4.
A minimal `argparse`-based CLI (`agentforge version`, `agentforge healthcheck`) and a
minimal FastAPI app (`GET /`, `GET /health`) both consume the same `core.health`
logic. The remaining nine subpackages (`agents, ingestion, retrieval, memory, tools,
models, evaluation, observability, integrations`) are empty except for a docstring
naming their future responsibility — no implementation, no placeholder abstractions.

Tooling: `ruff` (lint+format), `mypy --strict`, `pytest` (+ `pytest-asyncio`,
`pytest-cov`, `httpx` for the FastAPI test client), `pre-commit`. `Dockerfile` (pinned
`python:3.12.7-slim-bookworm` base, pinned `uv` binary) builds the health API image.
`docker-compose.yml` adds Postgres (`postgres:16.4-alpine`), Qdrant
(`qdrant/qdrant:v1.11.0`), and Redis (`redis:7.4-alpine`) behind an `infra` compose
profile — genuinely optional; nothing in the code queries any of them yet.
`.github/workflows/ci.yml` runs lint/format-check/typecheck/test on push and PR.

**Actual verification results** (all commands run for real this session; see exact
output transcript in the session that produced this entry):

| Check | Command | Result |
|---|---|---|
| Dependency install | `uv sync` | OK — resolved 49 packages, installed 48, using CPython 3.12.2 (anaconda) satisfying the `>=3.12,<3.13` pin |
| Lint | `uv run ruff check .` | **Pass** — "All checks passed!" (after fixing one real `E501` line-length violation found by the first run) |
| Format check | `uv run ruff format --check .` | **Pass** — "43 files already formatted" (after applying `ruff format .` once; ruff 0.17.6 also formats fenced Python code blocks inside `.md` files — 4 files needed cosmetic reformatting, applied) |
| Type check | `uv run mypy src --strict` | **Pass** — "Success: no issues found in 20 source files" (after fixing one real `no-any-return` error in `core/logging.py`'s `get_logger`, resolved with an explicit `cast`) |
| Tests | `uv run pytest -v` | **Pass** — 39 passed, 0 failed, 1 warning (`StarletteDeprecationWarning`: `starlette.testclient` + `httpx` is deprecated in favor of `httpx2` — noted below, not acted on) |
| CLI | `uv run agentforge version` / `agentforge healthcheck` | Both ran for real: `version` printed `agentforge 0.1.0`; `healthcheck` printed the real JSON health report (exit 0, all three optional services correctly reported `not_configured`); re-run with `DATABASE_URL=postgresql://localhost:1/db` correctly reported `postgres: unreachable` and overall `status: degraded` with exit code 1 |
| API | `uvicorn agentforge.api.app:app` + `curl` | Ran for real on `127.0.0.1:8123`: `GET /` and `GET /health` both returned correct JSON with HTTP 200, structured log line emitted for the health check |
| Docker build | `docker build -t agentforge:dev .` | **Pass** — built successfully (Docker Desktop was not running at first; started it, then built). Confirms `python:3.12.7-slim-bookworm` and `ghcr.io/astral-sh/uv:0.5.4` are real, resolvable pinned tags |
| Docker run (smoke test) | `docker run agentforge:dev` + `curl /health` | **Pass** — the built image's default `uvicorn` command served a correct `/health` response |
| Compose config | `docker compose config` / `--profile infra config` | **Pass** — bare config includes only `app` (confirms the `infra` profile correctly gates Postgres/Qdrant/Redis out by default); `--profile infra config` shows all four services with the pinned image tags resolved correctly |

**Limitations / environment notes**:

- No git remote exists, so `.github/workflows/ci.yml` has not actually been exercised
  by GitHub Actions — only the equivalent commands were run locally, successfully.
- The Postgres/Qdrant/Redis containers themselves were never started (no code needs
  them yet) — only compose's static config validation ran, per the approved plan's
  scope. The Docker *image build and run* (the `app` service) was exercised for real,
  beyond what the plan strictly required, since Docker was available this session.
- `pytest` emitted one real deprecation warning (`StarletteDeprecationWarning`,
  recommending `httpx2` in place of `httpx` for `starlette.testclient`) in this
  environment's installed Starlette/FastAPI versions. Not acted on this session —
  no unverified dependency was guessed at; worth revisiting when `tests/unit/api`
  grows.
- System Python is 3.14.7 (very new); the project pins 3.12 via `uv` specifically to
  avoid relying on that version's still-maturing wheel ecosystem for libraries later
  phases will need. `uv` satisfied the pin using an existing anaconda 3.12.2
  interpreter rather than downloading its own — also valid against the `.python-version`
  constraint.
