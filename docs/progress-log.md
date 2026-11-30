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

## 2026-11-30 — Phase 1: Data ingestion pipeline

**Roadmap reordering**: the original roadmap put a general ingestion pipeline at (old)
Phase 3, after a demo-specific agent loop. This phase's request reordered that: a
source-agnostic ingestion pipeline now comes first (Phase 1), split from embeddings/
hybrid retrieval (now Phase 4, building on this phase's output rather than re-ingesting).
`docs/ROADMAP.md` was rewritten to reflect this; old Phases 1–9 are now 2–10 with
otherwise unchanged scope. `docs/ARCHITECTURE.md`, `docs/adr/0001-architecture.md`,
`docs/RESEARCH_PLAN.md`, and `docs/DATA_FLOW.md` had every phase-number cross-reference
updated to match — checked individually, not just a blind find-and-replace (a couple of
range expressions like "Phase 1–2" needed hand-fixing after the mechanical pass).

**Source verification done before writing any connector** (live GitHub API calls + raw
file fetches, recorded in `docs/DATA_SOURCES.md`):
- `open-telemetry/opentelemetry.io`: CC-BY-4.0 content license, 133MB — too large to
  clone fully; verified `content/en/docs/concepts/` as a small, clean subset target.
- `open-telemetry/opentelemetry-demo`: Apache-2.0, 62MB.
- `kubernetes/website`: CC-BY-4.0, 579MB — verified `content/en/docs/concepts/overview/`
  as a small subset target.
- `danluu/post-mortems`: **no LICENSE file** — flagged explicitly and treated as
  internal-indexing-only (one file ingested, not redistributed as a standalone copy).
- `logpai/loghub`: custom in-repo research license (free use + attribution); verified
  the repo ships small `*_2k.log` reproducible samples directly (e.g. `Linux/Linux_2k.log`,
  216KB) — the full per-dataset archives are multi-GB and hosted externally on Zenodo,
  confirmed out of scope for this subset.

**What was built**: `core.models` gained `Document`/`DocumentMetadata` (+ `DocumentType`/
`SourceType`); `core.errors` gained an `IngestionError` hierarchy
(`ConnectorError`/`ConnectorTransientError`/`ConnectorAuthError`/`ConnectorRateLimitError`/
`ConnectorNotFoundError`/`DocumentParsingError`); `core.config.Settings` gained
`data_dir`/`github_token` (the latter a `SecretStr`, never logged). New `ingestion`
package: `config.py` (YAML-loaded `SourceConfig`/`IngestionConfig`), three connectors
(`LocalDirectoryConnector`, `GitRepositoryConnector` — shallow + cone-mode sparse git
clone via subprocess, `GitHubApiConnector` — REST Contents API via `httpx`), four parsers
(`MarkdownParser`, `HtmlParser` — stdlib `html.parser`, `SourceCodeParser`,
`LogParser`/`TabularParser`) plus a catch-all `TextParser`, `hashing.py` (sha256 +
in-run dedup), `manifest.py`/`checkpoint.py` (JSON persistence), `retry.py` (backoff +
jitter, honors a rate limiter's exact retry-after), `rate_limit.py` (adaptive — reads
GitHub's real `X-RateLimit-*` headers), `report.py` (structured `IngestionReport`), and
`pipeline.py` tying it together with bounded concurrency (`asyncio.Semaphore`).
`agentforge ingest {list-sources,run,stats}` added to the CLI. `pyyaml` and `httpx`
(promoted from dev-only) added as direct runtime dependencies.

**Design decision, found during implementation, not in the original plan**: the plan's
`SourceConnector`/`DocumentParser` protocols were going to live in `core.protocols`, but
putting them there would make `core` depend on `ingestion`'s `SourceItem`/`FetchedItem`
value objects — violating `core`'s own "no deps on other packages" rule from
`ARCHITECTURE.md` §3. Fixed by keeping those protocols inside `ingestion` itself (only
`Document`/`DocumentMetadata` cross into `core`, since only those are needed by later
phases) — noted here since it's a real correction to the approved plan, not silently
diverging from it.

**Actual verification results** (all run for real this session):

| Check | Result |
|---|---|
| `ruff check` / `format --check` | Pass, after fixing real line-length violations and letting `ruff format` apply its own (cosmetic) fixes |
| `mypy --strict src` | Pass, after fixing one real type-inference failure (a lambda with a default-arg capture in `pipeline.py`, replaced with a named async closure) |
| Unit tests | **116 passed**, 0 failed (connectors tested against a real local git repo created via `git init`/`commit`, and against `httpx.MockTransport` for the GitHub API including real 404/403-rate-limit/`X-RateLimit-*` response shapes; parsers tested against both valid and deliberately malformed input; pipeline tested for duplicate ingestion, incremental updates, malformed documents, and connector failures, per the request) |
| `agentforge ingest run` against all five **live** sources | **Pass — 55 documents ingested, ~11MB on disk (`data/raw` + `data/processed`), 0 failures.** Per-source: `otel-io-concepts` 20 docs/4.6MB, `otel-demo-docs-and-email-service` 10 docs/884KB, `k8s-docs-concepts-overview` 20 docs/3.9MB, `danluu-post-mortems` 1 doc/96KB, `loghub-linux-sample` 4 docs/548KB. Elapsed time per source ranged ~0.6s (single-file GitHub API fetch) to ~2.1s (sparse git clone); full five-source run ≈ 7s |
| Second `ingest run --all` (incremental sync) | **Pass** — every source reported `items_parsed: 0`, 100% `items_skipped_unchanged`; the two `github_api` sources made **zero** HTTP requests (confirmed via request logging) because their blob-sha change tokens matched before any fetch; the three `git_repository` sources still did a cheap local disk read for root-level loose files (a known, documented limitation — their blob-sha fast path is scoped to the configured sparse directories, not root files) but correctly detected them as unchanged via the content-hash fallback |
| Integration test suite (`pytest -m integration`) | **10 passed** in 13.4s against the live sources — the same behavior verified manually above, now covered by an automated, re-runnable test |
| `agentforge ingest stats` | Ran for real against `otel-io-concepts`; correctly reported manifest document counts by type and the latest `IngestionReport` |

**Real bug found and fixed mid-session**: the `otel-demo-docs-and-email-service` source's
initial config assumed the `email` service was Python (`include_globs: ["*.py", ...]`)
and used a literal `"Dockerfile"` glob. The first real run against the live repo showed
this was wrong on both counts — `fnmatch.fnmatch` requires a full-string match, so
`"Dockerfile"` never matches a nested `src/email/Dockerfile` path, and the service turned
out to be Ruby (`email_server.rb`, `Gemfile`), not Python — so the first run silently
captured only docs, zero source code, from a source whose whole point was to demonstrate
source-code ingestion. Caught by inspecting the actual manifest contents after the run
(not assumed correct from a "0 failures" report alone), fixed in
`configs/ingestion/sources.yaml` (`*.rb`, `*Gemfile*`, `*Dockerfile` — glob-prefixed for
nested paths), and re-run clean: `src/email/email_server.rb` and `src/email/Dockerfile`
now correctly ingested as `source_code`. This is exactly why "0 failures" in a report is
necessary but not sufficient evidence of correctness — the actual content was checked.

**Limitations / honestly reported**:

- `danluu/post-mortems` has no declared license; ingested for internal use only, not
  redistributed, per `docs/DATA_SOURCES.md`.
- The `GitHubApiConnector`'s directory listing is one level deep (no recursion into
  subdirectories) — sufficient for the two sources configured this phase, documented as
  a real scope limit, not silently assumed away.
- Root-level loose files in `git_repository`-sourced documents don't get the blob-sha
  fast-path skip (scoped to configured sparse paths only) — they're still correctly
  deduplicated via content hash, just with one extra local disk read per run; noted in
  `git_repository.py`'s connector and here, not fixed this phase (real but minor).
- One pre-existing warning carries over from Phase 0: `StarletteDeprecationWarning`
  recommending `httpx2` over `httpx` for `starlette.testclient` — still not acted on.
- No GitHub token was used for this session's real runs; all requests stayed well under
  the unauthenticated 60/hour limit (confirmed by the request counts in the table above).
  `GITHUB_TOKEN` support exists and is documented but unexercised this session.
