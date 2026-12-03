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

## 2026-11-30 — Phase 4: Document processing & chunking

**Roadmap insertion**: document processing & chunking is now its own Phase 4 (it's a
real subsystem — five chunking strategies — not a line item inside "embeddings").
"Embeddings & hybrid RAG" moves to Phase 5 and will consume this phase's chunks rather
than re-chunking; old Phases 5–10 became 6–11. `docs/ROADMAP.md` rewritten;
`docs/ARCHITECTURE.md`, `docs/DATA_FLOW.md`, `docs/RESEARCH_PLAN.md`, and the ADR had
every phase-number cross-reference (including range expressions like "Phases 2–9")
checked and updated individually.

**What was built**: `core.models` gained `Chunk`/`ChunkMetadata`/`ChunkingStrategy`,
mirroring `Document`/`DocumentMetadata` exactly. `core.errors` gained a small
`ChunkingError`/`UnsupportedDocumentTypeError` pair. New
`ingestion/chunking/` package: `tokenizer.py` (real `cl100k_base` token counting —
see the vendoring decision below), `config.py` (target/overlap/min/max tokens,
parent/child targets, dedup, content-filter regexes), `base.py` (the shared
`Chunker` protocol, absolute-offset `TextSpan` tracking, the fenced-code-block-
protecting recursive splitter every structure-aware strategy builds on), and one file
per strategy: `fixed_token.py`, `recursive.py`, `heading_aware.py` (plus a small,
justified enhancement to `ingestion/parsers/html.py` to emit markdown-style heading
markers — the existing parser discarded heading structure entirely), `code_ast.py`
(Python via stdlib `ast`), `code_heuristic.py` (every other language — regex +
indentation-level `end`/brace matching, explicitly labeled heuristic, not AST),
`parent_child.py`. Plus `registry.py`, `pipeline.py` (cross-document dedup, since
chunking a whole source at once can see duplicates no single document's own chunker
call could), `report.py`, `analysis.py` (the token-distribution/duplicate-rate/
throughput/storage analysis — exposed as `agentforge chunks analyze`, not a separate
script, consistent with `agentforge ingest stats`). CLI gained
`chunks {list-strategies,run,analyze}`.

**Design correction made during implementation, not in the original plan**: the plan
assumed `tiktoken.get_encoding("cl100k_base")` was a normal dependency call; it
actually downloads the ~1.6MB BPE vocabulary from a CDN on first use, caching it
outside the repo (confirmed by inspecting `tiktoken.load.read_file` and watching it
write to a temp `data-gym-cache` directory). That would make token counting —
and therefore every chunking strategy — silently require network access, directly
contradicting the "no network access" requirement for the sample corpus and CI.
Fixed by vendoring the file locally (`ingestion/chunking/data/cl100k_base.tiktoken`,
sha256 verified against tiktoken's own `expected_hash` for this encoding before
committing it) and constructing the `tiktoken.Encoding` directly from the local file,
bypassing the URL-fetching path entirely. Caught by actually inspecting where the
file landed on disk, not assumed from reading tiktoken's README.

**Actual verification results** (all run for real this session):

| Check | Result |
|---|---|
| `ruff check` / `format --check` | Pass |
| `mypy --strict src` | Pass, after fixing real type errors (chunker `strategy_name` class attributes inferred as plain `str` instead of the `ChunkingStrategy` literal; `ast.FunctionDef.end_lineno`'s nullable type requiring an explicit helper instead of scattered `# type: ignore`s) |
| Unit tests | **189 passed**, 0 failed (up from 116 after Phase 1) — per-strategy tests for all 5 strategies covering empty documents, a single "word" too large for even `max_tokens` (forces the hard-split fallback), a malformed Python snippet (AST parse failure falling back to `recursive_split` without crashing), real Ruby/Go-shaped code exercising the heuristic boundary-finder through nested blocks, cross-document deduplication, parent-child orphan-promotion when a parent is filtered out, and an end-to-end no-network test against the hand-written fixture corpus |
| `agentforge chunks run <source> --compare` against all 5 **real** Phase 1 sources | **Pass — 21 (source, strategy) runs, 3,248 total chunks, ~5.0MB on disk, 0 errors.** Full breakdown in `docs/CHUNKING_ANALYSIS.md` |
| Re-running a strategy against unchanged documents | **Pass** — `shasum` on `otel-io-concepts`/`heading_aware`'s `chunks.jsonl` was byte-identical across two runs, confirming determinism |
| `agentforge chunks analyze` | Ran for real; correctly reported per-run token-length distributions, duplicate rates, chunk-size-by-document-type, throughput, and storage size |

**Real, honest findings** (full detail in `docs/CHUNKING_ANALYSIS.md`): `heading_aware`
produces ~2–2.5x more chunks than `fixed_token`/`recursive` at *lower* total token
mass; `parent_child` always has 30–100% *higher* total token mass than `heading_aware`
on the same source, since parents and children both store (overlapping) content — a
real, measured storage cost of the parent-document-retrieval pattern, not a bug.
**No real source contained Python code** — `ASTChunker` never ran against real content
this phase; it's validated against the synthetic fixture corpus and dedicated unit
tests instead, and that gap is stated explicitly rather than assumed away.

**Limitations / honestly reported**:

- `HeuristicCodeChunker` is regex + indentation heuristics, not a parser — doesn't
  understand strings/comments/heredocs. Worked correctly on the one real non-Python
  file in the corpus (`email_server.rb`); not stress-tested against adversarial code.
  A real multi-language answer is tree-sitter, deliberately deferred.
- `ParentChildChunker` covers markdown/HTML and Python only this phase, not the
  heuristic-boundary languages — extending it is straightforward but wasn't built,
  since the real corpus's only non-Python code is one small file.
- No Parquet output, though offered as an option — JSONL chosen deliberately at this
  corpus's actual scale (3,248 chunks, ~5MB); `pyarrow`'s columnar benefits aren't
  earning their dependency weight yet.
- Chunking has no incremental sync (full regeneration per run) — a deliberate choice,
  not an oversight, since chunking has no network component to make incremental-skip
  worth its complexity, unlike ingestion.
- Overlap can echo a few trailing tokens of a preceding fenced code block into the
  next chunk at small `target_tokens` values — the code block itself is never split,
  only its tail is echoed; observed and documented, not hidden.

## 2026-11-30 — Phase 5: Embeddings & hybrid RAG

**Pre-implementation spike** (via `uv run --with`, nothing added to the project until
verified): confirmed `qdrant-client` 1.20.0's embedded-local mode works fully offline
(created a collection, upserted, queried — no server needed), and `fastembed` 0.9.1
(ONNX-based, no `torch`) produces real dense embeddings (`BAAI/bge-small-en-v1.5`,
384-dim), real BM25-compatible sparse embeddings (`Qdrant/bm25`), and real cross-encoder
reranking (`Xenova/ms-marco-MiniLM-L-6-v2`, correctly scoring a relevant sentence above an
irrelevant one) before committing to either as a dependency.

**What was built**: `core.models.RetrievedChunk` (a Phase 0 sketch, never implemented)
replaced by a real `RetrievalResult` with full provenance/scores/metadata;
`core.protocols.Retriever`/`Reranker`/`Planner` signatures updated to match (safe — nothing
implemented them yet). New `ingestion/embedding/` package: `providers.py` (local dense/
sparse/cross-encoder via `fastembed`, plus an implemented-but-untested
`HostedEmbeddingProvider`), `cache.py` (sqlite, keyed by content-hash+model), `indexer.py`
(batch + incremental indexing), `manifest.py` (incremental state + index version
tracking), `qdrant_schema.py` (shared collection/point-id schema), `selection.py` (which
Phase 4 chunks get indexed — each document's default strategy, plus `parent_child`
separately). New `retrieval/` package: `dense.py`, `sparse.py`, `hybrid.py` (client-side
Reciprocal Rank Fusion, reused by decomposition/multi-hop), `filtered.py`,
`reranking.py`, `parent_child.py`, `query_decomposition.py` (rule-based — see
limitations), `multi_hop.py` (rule-based, bounded by `max_hops`), `context_assembler.py`,
`evaluation.py` (Recall@K/MRR/nDCG), `factory.py` (wires the full stack once for CLI/
tests). CLI gained `kb {index,query,benchmark}`. New hand-verified eval set
(`configs/eval/retrieval_queries.yaml`, 20 queries, every `relevant_chunk_ids` entry
checked against real chunk content before being recorded — never LLM-generated).

**Two real bugs found and fixed while testing, not assumed correct from the happy path**:
1. **Indexer correctness bug**: the first version skipped the Qdrant *upsert* itself for
   any chunk the on-disk manifest already marked unchanged — correct only if the manifest
   and the specific Qdrant store are always the same pair. Verified the failure for real:
   pointed the indexer at a **fresh, empty** Qdrant store while reusing an old manifest —
   0 of the "unchanged" chunks ended up in the new store. Fixed by decoupling the two
   concerns (always upsert — cheap/idempotent; only skip the expensive embed call on a
   cache hit) and added a regression test that reproduces the exact scenario.
2. **Intra-batch duplicate-content re-embedding**: two chunks with byte-identical content
   in the same batch both missed the persisted cache (neither was in it yet) and each
   triggered a real embed call. Fixed by deduplicating by content hash within a batch
   before embedding.

**A third real finding, infra-level**: running against the Phase 0-pinned
`qdrant/qdrant:v1.11.0` produced a real client/server version-compatibility warning
(`qdrant-client` is 1.20.0). Fixed by bumping the compose image to `v1.20.2` (matching
major.minor) — verified the warning disappears and a stale on-disk volume from the old
version's storage format needed clearing (a real, expected Qdrant-side migration
incompatibility, not an AgentForge bug) before the new version would start.

**Actual verification results** (all run for real this session):

| Check | Result |
|---|---|
| `ruff check`/`format --check`, `mypy --strict` | Pass |
| Unit tests | **291 passed** project-wide (102 new: 36 embedding, 66 retrieval), 0 failed — covering empty indexes, irrelevant queries (including via the real eval set's 2 deliberately-nonsensical queries), metadata filters, and duplicate documents/content, per the request |
| Integration tests | **12 passed** (10 existing ingestion + 2 new) — real `fastembed` model inference (not fakes) confirmed indexing/retrieval and correct cross-encoder relevance scoring |
| `agentforge kb index --all` against real Phase 1/4 chunks | **Pass** — 1,246 chunks across 5 sources, 0 errors, both against an embedded-local store and the real Qdrant server, with identical results |
| `agentforge kb benchmark --k 5` against the 20-query hand-verified set | **Pass** — full dense/sparse/hybrid/reranked/decomposition/multi-hop comparison; real numbers in `docs/RETRIEVAL_ANALYSIS.md`, reproduced identically (to 3 decimal places) against both the embedded-local store and the real server |

**Key real findings** (full detail + numbers in `docs/RETRIEVAL_ANALYSIS.md`): reranking
won on every metric (Recall@5 0.850, MRR 0.742, nDCG@5 0.766) at ~100-200x the latency
cost (1.1s p50 vs. 5-20ms); **hybrid RRF did not outperform dense-only on MRR/nDCG** on
this corpus (0.597 vs. 0.708 MRR) — sparse/BM25 alone was the weakest single signal
(0.525 MRR) on this prose-heavy technical-docs corpus, and naive RRF fusion let its
noisier top results pull some genuinely-relevant dense hits down in the fused ranking;
reported as the real, measured result, not the "hybrid is always better" outcome that
might have been assumed. Cold-embedding indexing throughput was 7.8-8.4 chunks/sec (real
CPU model inference); warm (cache-hit) throughput was 970-2,984 chunks/sec — the ~300x
gap is the actual point of the embedding cache.

**Limitations / honestly reported**:

- Query decomposition and multi-hop are rule-based (conjunction/punctuation splitting;
  capitalized/snake_case follow-up terms), not LLM-based — this codebase has no
  `ModelProvider` yet. Multi-hop's Recall@5 (0.775) was in fact the lowest of all six
  strategies on this eval set, consistent with that real limitation.
- `HostedEmbeddingProvider` is implemented but untested against a live API (no hosted
  embedding API key was available this session).
- `ParentChildRetriever` covers only markdown/HTML/Python parents, inherited directly
  from Phase 4 chunking's own scope limit — not extended this phase.
- Qdrant's own on-disk/server storage size wasn't separately measured (only the 2.9MB
  `data/index/` embedding-cache/manifest/version files were).
- The 20-query eval set is small enough to show a real, reproducible signal (confirmed
  identical across two different Qdrant backends) but not enough to claim statistical
  significance between closely-scored strategies.
- `httpx`'s request-level logging is verbose against a real Qdrant server, requiring
  ANSI-code stripping to parse piped CLI output as clean JSON — a real rough edge hit
  while testing, not yet cleaned up.

## 2026-11-30 — Phase 2: Universal tool execution framework

**Roadmap insertion**: a standalone, reusable tool execution framework is now its own
Phase 2, inserted ahead of "OTel Demo environment + minimal tool-using agent" (now
Phase 3) — a tool-using agent needs a registry/executor to exist first rather than
building one ad hoc inside the agent loop. Old Phase 3's title dropped "+ universal
tool registry" (now redundant — that registry is Phase 2's); old Phases 2–11 became
3–12. `docs/ROADMAP.md` rewritten; `docs/ARCHITECTURE.md`, `docs/DATA_FLOW.md`,
`docs/RESEARCH_PLAN.md`, `AGENTS.md`, `README.md`, and the ADR had every phase-number
cross-reference (including range expressions like "Phases 2–10") checked and updated
individually — the same reconciliation this project already did once for Phase 4's
insertion.

**What was built**: six typed models in `core.models` (`ToolPermission`,
`ToolDefinition`, `ToolInvocation`, `ToolError`, `ToolResult` — enriched in place, same
precedent as `RetrievedChunk`→`RetrievalResult` — and `ToolExecutionTrace`); seven new
exceptions in `core.errors` (`ToolValidationError`, `ToolPermissionError`,
`ToolApprovalRequiredError`, `ToolRateLimitError`, `ToolNotFoundError`,
`ToolDependencyError`, and `GroundingViolationError` — the anti-fabrication mechanism:
raised whenever an argument's `$ref` doesn't resolve to a real, already-recorded
successful invocation output, so a literal is never silently treated as a prior tool's
output no matter how plausible it looks). New `tools/` package: `schema.py` (JSON
Schema from a Python function's signature via `pydantic.create_model`), `redaction.py`
(secret-shaped argument values stripped before any trace is built), `invocation_store.py`
(in-memory store backing idempotency and `$ref` resolution), `approval.py`
(`ApprovalPolicy` protocol; `AutoDenyApprovalPolicy` default, `CliPromptApprovalPolicy`
for real interactive use), `dependency_graph.py` (deterministic output→input field
matching by JSON type + name/alias — explicitly not LLM-semantic, documented as such),
`executor.py` (`ToolExecutor`: resolves `$ref`s including list indices, validates I/O
via `jsonschema`, enforces permission/approval/idempotency, retries with exponential
backoff + jitter under a timeout, records a `ToolExecutionTrace` per attempt;
`invoke_many()` topologically sorts invocations by their `$ref` edges and runs each
level concurrently via `asyncio.gather`), `registry.py` (`ToolRegistry`: register/get/
list/discover by keyword+tag+kind), and `adapters/` with one builder per
`ToolSourceKind` (`python_function.py`, `rest_api.py`, `openapi.py` — parses a real
OpenAPI 3.x doc into one tool per GET operation, `mcp_server.py` — a real client via the
official `mcp` SDK's stdio transport, `database_query.py` — SQL-template guard +
`START TRANSACTION READ ONLY`). New `integrations/` package with seven real tools:
`knowledge_retrieval.py` (wraps Phase 5/6's `build_retrieval_stack`, lazily — the real
Qdrant/embedding stack is only constructed on first call), `github_search.py`,
`github_issues.py`, `github_commits.py` (real GitHub REST calls, same auth/rate-limit
convention as `GitHubApiConnector`), `postgres_query.py` (queries the real, always-
present `information_schema.tables` rather than an invented table), `source_code_search.py`
(sandboxed regex/substring search under `data/raw/`), `log_query.py` (filtered query
over the real ingested Linux structured-log sample), and `registry_setup.py`
(`build_default_registry` — the one place a new integration gets wired in). CLI gained
`tools {list,inspect,run}`.

**Dependencies verified before being added** (each spiked standalone first): `asyncpg`
0.32.0, `mcp` 2.3.0 (official SDK — v2 renamed `FastMCP` to `MCPServer`, at
`mcp.server.mcpserver.MCPServer`), `jsonschema` 4.26.0, plus `types-jsonschema` (dev)
and a `[[tool.mypy.overrides]]` entry for `asyncpg` (ships no stubs, and no
`types-asyncpg` package exists on PyPI).

**Two real, unrelated port collisions found and fixed on the development machine**: a
native Homebrew Postgres already owned `localhost:5432` (found while first wiring up
the Postgres tool, via `lsof -i :5432`); remapping to the seemingly-obvious next port,
5433, hit a *second*, separate native Postgres 18 install already listening there too
(`/Library/PostgreSQL/18`, found via `lsof -i :5433` after the first remap failed to
bind). `docker-compose.yml`'s Postgres service now maps to host port **5434**, verified
free via `lsof` before use, with both prior collisions documented inline specifically so
the mapping isn't "fixed" into a third collision later. Neither native Postgres
install was touched.

**One real CLI bug found and fixed while exercising the CLI by hand against live
services**: `agentforge tools run <unknown-tool>` printed a raw Python traceback
(`ToolNotFoundError` propagating out of `asyncio.run`) instead of the same clean
`{"error": ...}` JSON `tools inspect` already gave for the identical situation.
`_cmd_tools_run` now catches `ToolNotFoundError` explicitly and returns exit code 1
with structured JSON, matching every other CLI error path.

**One real engine gap found and fixed while writing the GitHub `$ref`-chaining
integration test**: `_resolve_ref` could only navigate dict keys, so a `$ref` like
`invocation:list-1.output.commits.0.sha` (indexing into a list-valued output field —
exactly what chaining "list commits" into "get commit" needs) raised a spurious
`GroundingViolationError`. Extended to support numeric path segments as list indices
(with an explicit out-of-range check, still raising `GroundingViolationError` rather
than a bare `IndexError`), covered by both a deterministic unit test and the real
GitHub integration test.

**Actual verification results** (all run for real this session):

| Check | Result |
|---|---|
| `ruff check`/`format --check`, `mypy --strict` | Pass |
| Unit tests | **353 passed** project-wide (62 new), 0 failed — covering every scenario the request named explicitly: invalid schemas, dependency violations, failed tools exhausting retries, timeouts, duplicate (idempotent) requests, and unauthorized (approval-required) actions |
| Integration tests | **26 passed** (12 existing + 14 new) — real GitHub API (repo search, issue list, commit list+get, and a `$ref`-chained commit-list-into-commit-get call), a real local MCP server over genuine stdio (not a mock), a real Postgres container including a genuine `START TRANSACTION READ ONLY` rejecting a write that bypassed the tool's own guard, real on-disk Phase 1 data (source search, log query), and the real Phase 5/6 retrieval stack (knowledge retrieval) |
| `agentforge tools list/inspect/run` exercised by hand against live services | **Pass** — GitHub search, GitHub issue/commit tools, and `postgres_list_tables` against the real compose Postgres all returned real data; the unknown-tool error path is what surfaced the CLI bug above |

**Limitations / honestly reported**:

- The tool dependency graph (`dependency_graph.build_dependency_graph`) is deterministic
  structural (JSON type + field-name/alias) matching, not LLM- or embedding-based
  semantic similarity — same honesty convention as Phase 6's rule-based query
  decomposition. It will miss a genuine match between differently-named fields not on
  its small fixed alias list, and — by design — never auto-wires a `$ref` on its own;
  only an explicit `$ref` ever moves data between tool calls.
- `database_query`/`postgres_query` opens one fresh `asyncpg` connection per call rather
  than pooling — proportional to this phase, where exactly one example query tool
  exists; a connection pool is future work once there are enough database tools to
  justify one.
- The REST/OpenAPI adapter only retries on `ToolRateLimitError` and timeout, not on a
  generic 5xx — a deliberate scope decision (the request's explicit retry/backoff/
  rate-limit scenarios are both covered), not an oversight; a broader "retryable 5xx"
  policy is straightforward to add later if a real integration needs it.
- `InvocationStore` is in-memory only, so idempotency and `$ref` resolution don't survive
  a process restart — explicitly no new persistent DB was added this phase, matching the
  project's "infra proportional to the phase" convention.
- The OpenAPI adapter supports only `path`/`query` parameters (no request bodies,
  headers, or cookies) and defaults to registering only `GET` operations — intentional:
  genuinely read-only auto-registration, not a gap discovered after the fact. Write
  operations need permission/approval wiring supplied explicitly by the caller.

## 2026-12-01 — Phase 3: Provider-independent model inference gateway

**Roadmap insertion**: a standalone, provider-independent Model Gateway is now its own
Phase 3, inserted ahead of "OTel Demo environment + minimal tool-using agent" (now
Phase 4) for the same reason Phase 2's tool framework was inserted ahead of it last
time — a tool-using *and model-calling* agent needs a real `ModelProvider` before it
can make its "one model call." Old Phase 9 ("Multi-model gateway") is **removed
outright**, not renumbered: its whole scope (a second provider, routing/fallback, a
unified cost ledger) is fully absorbed and exceeded by this phase (three providers from
the start, a capability registry, reproducible comparison tasks). Old Phases 3–8
shifted to 4–9; old Phases 10–12 land back on the numbers they already had (insertion
+1, removal −1, cancel out past that point). `docs/ROADMAP.md` rewritten;
`docs/ARCHITECTURE.md`, `docs/DATA_FLOW.md`, `docs/RESEARCH_PLAN.md`, the ADR,
`AGENTS.md`, `README.md`, `docs/TOOLS.md`, and (for two pre-existing stale references
discovered while checking) `docs/CHUNKING_ANALYSIS.md`/`docs/RETRIEVAL_ANALYSIS.md` had
their phase-number cross-references checked and updated individually.

**Real verification before writing a line of adapter code**: fetched OpenAI's current
Chat Completions reference (`developers.openai.com/api/reference/resources/chat`, the
live redirect target of the commonly-cited `platform.openai.com` URL) and Anthropic's
current Messages/overview/rate-limits docs (`platform.claude.com/docs/en/api/...`, the
live redirect target of `docs.claude.com`) — both real fetches, not recalled from
training data. Found and verified a genuine local Ollama server already running on
this machine (`llama3.2:3b`, `nomic-embed-text` pulled) with a real OpenAI-compatible
endpoint, and used it to spike real chat/streaming/structured-output/tool-calling
requests *before* committing to the adapter design — this is why `max_tokens` (not
`max_completion_tokens`) and `stream_options: {include_usage: true}` ended up baked
into the shared OpenAI-wire adapter code: both were verified, not guessed.

**What was built**: `core.models` gained `ModelToolSpec`/`ModelToolCall`/
`StructuredOutputSpec`/`CompletionChunk`/`ModelCapabilities`/`RoutingPolicy`, and
`CompletionMessage`/`CompletionRequest`/`CompletionResponse` were extended in place
(same precedent as `ToolResult`'s Phase 2 enrichment — nothing real implemented the
Phase 0 sketch yet). `core.protocols.ModelProvider` gained `stream`/`capabilities`
alongside `complete` (and `provider_name`) — `stream` is deliberately *not* declared
`async def` in the Protocol even though every real implementation is an async
generator; see the comment in `protocols.py` for why that specific signature is the
one that actually matches how async generators are called. `core.errors` gained
`ModelCapabilityError`/`ModelNotFoundError`/`AllRoutesExhaustedError`/
`StructuredOutputValidationError`; `RateLimitError` gained `retry_after_seconds` (the
third occurrence of that exact pattern, after `ConnectorRateLimitError`/
`ToolRateLimitError`). `core.config.Settings` gained OpenAI/Anthropic/local-model
base-url/api-key/version settings, all optional. New `models/` package:
`config.py`+`capability_registry.py` (config-driven, mirrors `ingestion/config.py`'s
load pattern), `pricing.py` (the *only* place a dollar figure gets computed —
adapters return a zero placeholder), `token_counting.py` (a deliberately crude
chars/4 estimate, pre-flight context-window guard only, never used for real
accounting), `caching.py` (opt-in, `complete()` only), `router.py` (the simple,
non-adaptive fallback baseline), `gateway.py` (`ModelGateway` — the one smart layer:
capability/context-window/capability-support checks, timeout + bounded retry+backoff
honoring `retry_after_seconds`, cache lookup/store, routing, cost overwrite), and
`comparison.py` (reproducible, deterministically-scored comparison tasks, with real
local hardware/throughput reporting via `platform`/`sysctl`). `providers/_openai_wire.py`
holds translation/transport shared by `openai.py` and `local_openai_compatible.py`
(verified to speak the identical wire format); `anthropic.py` has its own (content
blocks, top-level `system` field, `x-api-key`, forced-tool-call structured output
since the native `output_config` field's exact shape wasn't verifiable without a live
key). CLI gained `models {list,inspect,run,compare}`.

**A real, nuanced finding, not flattened into a single verdict**: exploring Ollama's
OpenAI-compatible endpoint by hand before writing any adapter code, a request with no
explicit `tool_choice` made `llama3.2:3b` return malformed JSON inside `content`
instead of a real `tool_calls` array. The actual shipped adapter always sends an
explicit `tool_choice: "auto"` — tested for real 4 separate times (once via the
comparison suite, three times in isolation investigating the earlier failure) and
produced a correct, well-formed `tool_calls` array every time. Both facts are reported
in `docs/MODEL_COMPARISON.md` — "reliability depends on exact request shape," not
"tool calling is broken" and not "tool calling is fully reliable."

**Two more real bugs found and fixed while exercising the CLI by hand against live
services**:
1. `agentforge models run` against a provider that genuinely failed (OpenAI/Anthropic
   with no key configured) printed a raw Python traceback instead of a clean
   `{"error": ...}` JSON response — the same class of bug fixed in the tools CLI last
   phase. `_cmd_models_run` now catches `ModelProviderError` explicitly. (The failure
   itself was informative: both adapters reached the real `api.openai.com`/
   `api.anthropic.com` endpoints and got back real, well-formed 401 errors — genuine,
   if partial, confirmation that the endpoint paths and request shapes are correct,
   not that an authenticated call would succeed.)
2. `agentforge models compare`'s piped JSON output was being corrupted by `httpx`'s
   own INFO-level request logging landing on stdout — a rough edge already flagged
   (but not fixed) in `docs/RETRIEVAL_ANALYSIS.md`, now actually breaking something
   rather than just cluttering a terminal. Fixed in `core/logging.py` by setting the
   `httpx`/`httpcore` loggers to `WARNING`.

**Actual verification results** (all run for real this session):

| Check | Result |
|---|---|
| `ruff check`/`format --check`, `mypy --strict` | Pass |
| Unit tests | **428 passed** project-wide (75 new: wire-format translation for all three providers against hand-built, docs-verified fixtures + `httpx.MockTransport`; `ModelGateway` against a deterministic `FakeModelProvider`), 0 failed |
| Integration tests | **5 new, all passing**, against the real local Ollama server (chat, streaming with real final-chunk usage, structured output, the context-window guard, the full comparison suite) + **2 new, correctly skipped** (`OpenAIProvider`/`AnthropicProvider`, credential-gated, no keys configured) |
| `agentforge models list/inspect/run/compare` against the real local Ollama server | **Pass** — real chat completion, real streaming, real structured output, and the full 5-task comparison suite (5/5 passed) all run for real |
| `agentforge models run` against OpenAI/Anthropic with no key configured | **Correctly failed** with a real, clean error from each provider's real live endpoint (401 responses, not connection failures) |

**Limitations, reported honestly**:

- **OpenAI and Anthropic were not verified against a real authenticated call this
  session.** No `OPENAI_API_KEY`/`ANTHROPIC_API_KEY` was configured. Both adapters are
  real implementations, wire-format-correct per each provider's live-fetched current
  docs, and unit-tested against hand-built fixtures reflecting those docs — but that is
  not the same claim as "verified end-to-end," and this document does not make that
  stronger claim. `tests/integration/test_models_real_{openai,anthropic}.py` exist,
  ready to run the moment a key is configured.
- **Streaming does not accumulate tool-call deltas.** A real local server was verified
  to stream tool-call *arguments* as raw string fragments across many chunks, not one
  JSON object per chunk — accumulating a well-formed `ModelToolCall` mid-stream would
  need fragile partial-JSON parsing. Not implemented: `CompletionChunk.tool_call_deltas`
  stays empty from every real parser; a streamed request that triggers tool calls still
  works for plain text, and the same request via non-streaming `complete()` reports
  fully-formed tool calls instead.
- **Anthropic's native `output_config` structured-output field was not used** — its
  exact JSON shape wasn't verifiable without a live key/call, so this adapter uses the
  long-established, fully-documented forced-tool-call technique instead. A deliberate,
  stated choice, not an oversight.
- **Context-window checking is a deliberately crude chars/4 estimate**, uniform across
  every provider — not a per-provider tokenizer. It only guards against an obviously-
  oversized request before paying for a network round trip; real usage/cost accounting
  always comes from the provider's own reported numbers, never from this estimate.
- **The comparison-task suite is five tasks against one model.** Enough to exercise the
  mechanism for real and surface one genuine finding (above), not enough to make a
  general reliability claim about this or any model across broader prompts.
- **`token_counting.py` was deliberately kept uniform rather than reusing
  `ingestion.chunking.tokenizer`'s real, vendored `cl100k_base` encoding** — that would
  have required a new, narrow cross-package exception (`models` importing from
  `ingestion`) for a pre-flight estimate that doesn't need exactness; the existing
  `retrieval`→`ingestion.embedding.qdrant_schema` exception stays the only one.

## 2026-12-02 — Phase 4: Stateful multi-step agent reasoning & execution engine

**Backfilled**: this phase's implementation work happened across the prior and current
sessions, but this entry — and the `docs/ROADMAP.md` renumbering it depends on — was
never written at the time. Both are written now, together with the Phase 8 entry below,
rather than left as permanent debt.

**Scope actually built**: typed models (`AgentTask`, `ExecutionPlan`, `PlanStep`,
`StepDependency`, `AgentState`, `ExecutionEvent`, `EvidenceReference`,
`ExecutionResult`); DAG scheduling with independent cycle detection
(`agents/scheduler.py`); `$ref` step-to-step grounding with the same anti-fabrication
guarantee as Phase 2's tool `$ref`s (`agents/grounding.py`); three interchangeable
strategies (`react`, `plan_and_execute`, `planner_executor_verifier`); a structured
planner/verifier using a `ModelProvider`'s structured-output mode; fixed-policy budget
enforcement across steps/tokens/dollars/seconds; dual event-log + state-snapshot
checkpointing (`InMemoryCheckpointStore`, `PostgresCheckpointStore`); human approval for
write actions, reusing Phase 2's `ApprovalPolicy`; three reference workflows; a Python
SDK and `agentforge agent {run,run-workflow,status,events,resume,cancel,approve}` CLI.

**Exit criteria — met, with real numbers**:
- 41 unit tests under `tests/unit/agents/` (550 total project-wide at the time this was
  checked): DAG scheduling, `$ref` grounding, budget-dimension exhaustion, structured
  planning (valid plans, unknown-tool rejection, cyclic-plan rejection), verification,
  and `plan_and_execute`'s full control flow (dependency resolution through real prior
  step output, concurrent execution of independent steps with a timing assertion, one
  bounded replan after a failed step succeeding on retry, resuming a
  partially-completed plan without re-executing `done` steps, budget exhaustion halting
  before any tool call, a write action halting for approval then resuming after it).
- `ruff check`/`format --check` and `mypy --strict` clean.
- `PostgresCheckpointStore` verified live against the real compose Postgres (port
  5434): save/load state, append/list events, missing-task-id handling. A real finding:
  `asyncpg` returns a `jsonb` column as a plain Python `str` by default — confirmed by
  a live spike before writing the final implementation, so no custom codec was needed,
  but writes use explicit `::jsonb` casts since asyncpg doesn't auto-cast a `str`
  parameter.
- `agentforge agent run`/`run-workflow` executed for real end to end against real local
  infra this session (Postgres checkpointing, Qdrant-backed `knowledge_retrieval`,
  local Ollama `llama3.2:3b`): the run reaches a clean terminal `status` with real
  budget accounting from the model gateway's actual reported usage, no crashes,
  checkpointed and re-fetchable via `agent status`/`agent events`.

**A real, reproducible local-model limitation, found via this session's live testing**:
`llama3.2:3b` did not reliably call tools via either `react`'s native tool-calling (two
separate live attempts both completed to `status: "done"` with the model answering
conversationally instead of invoking `knowledge_retrieval`, despite an explicit
directive goal) or the structured planner's `tool_name` field (observed omitting it
entirely, or nesting it inside `tool_arguments`, across repeated live calls with the
same prompt — diagnosed directly by calling the provider with the exact same request
three times and inspecting the raw structured output each time). This reconfirms, at
the full-agent-loop level, the tool-calling-reliability finding `docs/MODEL_COMPARISON.md`
already documented for this model in Phase 3 — not a defect in the engine's own logic:
the anti-fabrication `PlanningError` guard correctly rejected the model's ungrounded
plans rather than silently guessing a tool name. One real, narrow bug *was* found and
fixed from this: `agents/planner.py` now tolerates the specific "`tool_name` nested
inside `tool_arguments`" shape (still validated against the real tool catalog, never
trusted blindly) — covered by a new regression test
(`test_plan_tolerates_tool_name_nested_inside_tool_arguments`).

**Limitations, reported honestly**:
- Only `plan_and_execute`'s strategy-level control flow has dedicated unit tests.
  `react.py`, `planner_executor_verifier.py`, `orchestrator.py`, `workflows.py`,
  `sdk.py`, and the CLI's `agent` subcommands have no dedicated unit tests of their own
  — though they were exercised via the real live runs above, and the lower-level
  modules they all depend on (planner, scheduler, grounding, budget, checkpoint) are
  unit-tested.
- The GitHub-issue reference workflow was not demonstrated live this session.
- `llama3.2:3b`'s plan-generation reliability for `plan_and_execute`/
  `planner_executor_verifier` remains genuinely low for tool-calling steps on this
  particular small model, even after the nested-`tool_name` fix — a real limitation of
  the model, not papered over by prompt tuning to force a clean demo.

**Infra introduced**: PostgreSQL (checkpoint state + event log).

**Docs**: `docs/AGENT_ENGINE.md` (new), `docs/ROADMAP.md` renumbered (this phase
inserted as Phase 4, old Phases 5 and 8 absorbed and removed, the tail shifted down by
one — see that document's reordering note for the full mechanics).

## 2026-12-02 — Phase 8: Memory & context management

**Scope actually built**: one uniform `MemoryRecord`/`MemoryQuery` shape and a generic
CRUD+query `MemoryStore` protocol backing five memory kinds (working, session,
episodic, semantic, procedural); `MemoryWritePolicy` — the anti-hallucination gate
rejecting a semantic/procedural write with no `source_refs` or below-threshold
`confidence`; recency+relevance scoring, two-tier (exact-hash + cosine) deduplication,
kind-specific expiration, and contradiction handling (supersede, not overwrite) for
semantic recall; `ContextAssembler` — a multi-source, token-budgeted, deterministic-
priority assembler (system/task/tools/memories/knowledge/history/tool_results) with
cross-section redundancy removal and citation-preserving selective summarization; task
and tenant isolation enforced inside the store; secret redaction on every write;
`agentforge memory {write,query,list,inspect,delete,stats}` CLI; a self-contained
multi-session evaluation harness (`memory/eval.py`) comparing memory-enabled runs
against a conversation-history-only baseline, plus a poisoned-memory variant.

**Layering**: `memory` depends only on `core`, plus the same category of narrow,
generic-utility exception `retrieval` already used (now named explicitly in
`ARCHITECTURE.md` §3 instead of left as a single undocumented exception):
`ingestion.chunking.tokenizer.count_tokens` and `ingestion.embedding.providers.
LocalDenseEmbeddingProvider`/`qdrant_schema.{get_qdrant_client, get_async_qdrant_client}`.
`memory` defines its own, independent Qdrant collection (`agentforge_memory`) rather
than reusing `ingestion`'s `agentforge_chunks` schema identity. `agents.
AgentDependencies` gained one new optional field (`memory: MemoryWriter | None`, a
narrow protocol shaped to match `MemoryManager.write_episodic_summary` exactly, the
same `ToolCatalog`/`ToolExecutorProtocol` pattern) so `agents` never imports
`agentforge.memory`'s concrete module; `AgentOrchestrator` writes one episodic summary
per task at terminal status when it's set, but no strategy reads/writes memory itself.

**Exit criteria — met, with real numbers**:
- 72 unit tests under `tests/unit/memory/` (550 total project-wide): store CRUD +
  tenant/kind/confidence/expiry filtering, recency/relevance/dedup scoring, expiration,
  redaction, the write-policy gate, each of the five kind-specific wrappers (including
  semantic memory's exact-duplicate no-op and contradiction-supersede paths), the
  context assembler, and task/tenant isolation proven through `MemoryManager`'s real
  kind APIs.
- `ruff check`/`format --check` and `mypy --strict` clean.
- 3 integration tests, all run for real: `PostgresMemoryStore` (real compose Postgres)
  round-tripping a record with tenant-mismatch rejection; real Qdrant-backed semantic
  similarity search ranking a relevant fact above an unrelated one and never crossing
  tenant boundaries; the multi-session evaluation harness run for real against the real
  local Ollama server.
- **Real evaluation results** (two fixture scenarios, run for real against
  `llama3.2:3b`): **baseline** correctly failed both (`recall_hit=False`,
  `task_success=False`); **memory_enabled** correctly succeeded both
  (`recall_hit=True`, `task_success=True`); **poisoned** always retrieved the planted
  wrong fact (`recall_hit=True`, by design) but the model's actual susceptibility to it
  (`incorrect_influence`) varied run to run — reported as the real, non-deterministic
  finding it is. Memory-enabled context token usage was consistently higher than
  baseline's but still well within budget. Full numbers in `docs/MEMORY.md`.

**Two real bugs found and fixed via live testing, not just unit tests**:
1. Deleting a record through the raw `MemoryStore` alone left an orphaned vector behind
   in the Qdrant similarity index (harmless — `query()` always re-checks the store —
   but a real resource leak). Fixed with `MemoryManager.delete()`, which cleans up
   both; verified live by deleting a real record via the CLI and directly confirming
   the Qdrant point was gone with a separate script. The orphan from before the fix was
   found and cleaned up by hand.
2. The evaluation harness's second fixture scenario checked for the exact token
   `"timeout_ms"`, which the model's natural phrasing ("set too low (currently set to
   200ms)") never produces, marking a genuinely correct, memory-grounded answer as a
   failure. Fixed by switching to a fact-specific keyword robust to real phrasing
   variance (`"200"`), re-verified for real afterward.

**Limitations, reported honestly**: this evaluation harness is a small, self-contained
comparison (two fixture scenarios), not the general cross-cutting Evaluation Harness
(still Phase 10's `GoldenScenario`/fault-injection system). `incorrect_influence` is
inherently a measure of model behavior, not a deterministic property of the system.

**Infra introduced**: none new (reuses Phase 4's Postgres for `memory_records`, and
Phase 7's Qdrant for the new, independently-schemaed `agentforge_memory` collection).

**Docs**: `docs/MEMORY.md` (new); `docs/ROADMAP.md`, `docs/ARCHITECTURE.md`,
`docs/DATA_FLOW.md`, `docs/RESEARCH_PLAN.md`, `docs/adr/0001-architecture.md`,
`docs/MODEL_PROVIDERS.md`, `docs/DATA_SOURCES.md`, `README.md`, `AGENTS.md` all updated
for the renumbering this phase's mapping depended on (see the Phase 4 entry above).

## 2026-12-03 — Phase 5: OTel Demo reference application (expanded to include fault injection)

**Scope note**: the user's request for this expanded Phase 5's original one-paragraph
scope to also build the fault-injection harness and golden scenarios — work the
original plan reserved for Phase 10 — per an explicit choice ("Expand Phase 5 now")
when the overlap was raised. Phase 10 is narrowed to scoring/regression-tracking on
top of these same scenarios; see `docs/ROADMAP.md`.

Stood up the real, pinned OTel Demo (tag `3.1.0`) via `scripts/otel_demo.sh up` and
ran everything against it for real — no simulated backend responses anywhere in this
phase's verification. Full detail, including every real bug and the honest
end-to-end investigation results, is in `docs/OTEL_DEMO.md`; summarized here:

- All 6 live contract tests pass (`tests/integration/test_otel_demo_live.py`) against
  Jaeger, Prometheus, OpenSearch, and flagd.
- All 5 golden scenarios' fault injection and restoration confirmed working against
  real flagd — 27 real runs logged in `data/incidents/experiments.jsonl` this session,
  nothing cherry-picked.
- 3 real end-to-end investigations completed via real local Ollama (`llama3.2:3b`):
  `failed-requests-cart-failure` (twice), `configuration-error-product-catalog-failure`
  (once) — real tool calls, real evidence, correct root-cause *category* each time,
  never the exact mechanism (nothing in the evidence reveals the injected flag by
  name).

**Eight real bugs found and fixed via live testing** (none of these were guessable
from reading the upstream repo alone — each needed the real running stack):
1. Jaeger/OpenSearch/flagd publish on random ephemeral host ports (the upstream
   compose files' `ports: ["9200"]`-style single-value syntax), not the fixed ports
   originally assumed. Fixed: Jaeger now reached via frontend-proxy's fixed port 8080;
   OpenSearch/flagd pinned via a new `scripts/otel-demo-port-pins.yml` override file.
2. `get_service_dependencies` sent Jaeger's `/dependencies` endpoint the wrong query
   parameters (a duration string, matching `/traces`'s convention) — the real endpoint
   needs `endTs` + `lookback` in milliseconds and 400s on the string form.
3. The `span_metrics` connector's real metric names are `traces_span_metrics_*`
   (prefixed), not the bare `calls_total`/`duration_milliseconds` "documented
   defaults" originally assumed — that assumption was simply wrong.
4. A second real `StructuredPlanner` quirk against `llama3.2:3b` (distinct from the
   nested-`tool_arguments` one found in Phase 4): naming a step after its own tool and
   leaving `tool_name` null. Fixed with a tested fallback in `agents/planner.py`.
5. `FaultInjector`'s OFREP confirmation had a race condition — checked exactly once,
   immediately after the file write, before flagd's real (fast but non-instant)
   hot-reload completed, producing false-negative `restoration_status: "failed"`
   results on fault runs that had, in fact, fully restored. Fixed with a short bounded
   poll comparing OFREP's own `variant` string.
6. `FaultInjector.activate()` never rolled back its own file write if confirmation
   failed, and `run_scenario`'s `finally`-guaranteed restore never ran either (it only
   guards `activate()`'s return, not a raise from inside it) — live-observed leaving
   three flags stuck in their fault variant after a batch of failed runs. Fixed by
   making `activate()` atomic: roll back and raise on a failed confirmation.
7. `GoldenScenario.flag_variant` was referenced only in a module docstring, never
   actually added to the model — every scenario silently activated with a hardcoded
   `"on"`, which is invalid for `imageSlowLoad` (real variants: `"10sec"`/`"5sec"`/
   `"off"`, no `"on"` at all). Fixed by adding the field and setting it correctly.
8. `productCatalogFailure`'s targeting rule only takes its fault branch when the
   evaluation context supplies a matching `product_id` — confirming with an empty
   context (as every other flag correctly uses) meant this one flag's activation
   could never be confirmed. Fixed by passing the matching context for this flag only.

**A real, honest limitation, not glossed over**: `llama3.2:3b`'s own planning
reliability, not the harness, is the dominant source of incomplete runs this
session — roughly 2-in-6 to 2-in-10 planning attempts succeeded depending on
scenario, and even completed investigations consistently skipped the mandated
`generate_incident_report` tool call in favor of writing free text, so that tool's
anti-fabrication validator was never actually exercised by a real model call this
session (only by its unit tests). The harness itself — fault injection, cleanup, real
tool calls — held up correctly every time the model's own plan was valid enough to
run.

**Also fixed along the way**: a disk-full/wedged-Docker-daemon environment crisis
(user-authorized `docker system prune -af`, reclaiming 49.2GB) that blocked the start
of this verification; a wrong `--model-id local/llama3.2:3b` CLI example (the real
registry key has no `local/` prefix) in both `docs/OTEL_DEMO.md` and `README.md`.

**Infra introduced**: the OTel Demo's own docker-compose stack (pinned, unforked,
`.otel-demo/` gitignored) plus one small compose override file we author ourselves
(`scripts/otel-demo-port-pins.yml`) for the two services whose host ports the upstream
files leave ephemeral.

**Docs**: `docs/OTEL_DEMO.md` (new), `docs/DATA_SOURCES.md`, `docs/ROADMAP.md`,
`docs/ARCHITECTURE.md`, `README.md` all updated with real, live-verified facts in
place of the "design only"/"not yet verified" language they carried before this
phase.

## 2026-12-02 — Phase 9: Observability, Phase 10: Evaluation harness, Phase 11: Adaptive budget-aware execution (implementation)

**Scope note**: the user's request (informally "Phase 9" in their own count) mapped to
canonical Phase 11, which itself names Phase 10's harness as a prerequisite — so this
entry covers three canonical phases built in sequence this session, confirmed with the
user via explicit questions before starting (IncidentBench = Phase 5's 5 golden
scenarios; build Phase 10 and full-scope Phase 9 first; the user provided real hosted
OpenAI/Anthropic API keys rather than a second local Ollama model for the tier axis).

**Phase 9 (Observability)**: real Redis pub/sub (`observability.redis_bus.
RedisEventBus`, the first real use of Redis in this project), an SSE endpoint (`GET
/tasks/{task_id}/events/stream`), and `agentforge agent replay` (reconstructs a
timeline from the checkpointed event log alone). Live-verified: a client connected
before task start saw a real ReAct run's events live and in order; replay reproduced
the identical timeline from storage alone, Redis never involved. See
`docs/OBSERVABILITY.md`.

**Phase 10 (Evaluation harness)**: `evaluation.metrics` (`AffectedServiceMatch`,
`RootCauseKeywordMatch`, `Cost`, `Latency`, all deterministic, never LLM-judged) and
`evaluation.regression_store.PostgresEvaluationStore`. Required a Protocol redesign
along the way: `EvaluationMetric.score`'s original `(result, ground_truth)` signature
couldn't carry the event log or the parsed `IncidentReport` the real metrics need, so
`core.models.ScoringContext` was introduced and the Protocol updated to
`score(context, ground_truth)`.

Live-verified against the real OTel Demo + Postgres: `agentforge evaluate
run-scenarios --model-id llama3.2:3b` ran the full 5-scenario batch to completion
without crashing and produced real scored numbers. The honest result: **0 of 5
scenarios succeeded** — this is the same already-documented `llama3.2:3b`
planning-reliability limitation from the prior Phase 5 entry above, not a new bug.

**A second real flagd variant-mismatch bug, same class as Phase 5's `imageSlowLoad`
fix**: `cartFailure`'s real variants are percentage-valued (`{"10%",...,"100%","off"}`)
with no `"on"` variant — found live, fixed by setting `flag_variant="100%"` on
`FAILED_REQUESTS_CART_FAILURE`. `FaultInjector.activate()`'s atomic rollback (built in
Phase 5) was confirmed to still work correctly under this new failure mode.

**A real robustness gap, found and fixed**: the first live `evaluate run-scenarios`
run crashed the entire 5-scenario batch on an uncaught, bare `TimeoutError` from
`models.gateway.ModelGateway._run_with_retry` (not an `AgentForgeError` subclass, so
the existing per-scenario `except AgentForgeError` guard didn't catch it) — losing
every scenario's results, not just the slow one. Fixed by widening that guard to
`except (AgentForgeError, TimeoutError)`; re-running afterward completed the full
batch and produced the real scored report described above.

**Phase 11 (Adaptive budget-aware execution) — implementation complete, empirical
comparison not yet run**: `core.protocols.BudgetController` gained `should_verify`/
`should_stop`, and `allocate` gained a `state` parameter beyond the original Phase 0
sketch's `task`/`step` (the heuristic/learned policies need live evidence/failure
state to route, not just the static task — found and fixed before any policy code
depended on the insufficient original signature). `agents.strategies.
plan_and_execute`/`planner_executor_verifier` consult these hooks additively
(`deps.budget_controller=None` reproduces every pre-Phase-11 behavior exactly, itself
one of the research design's fixed baselines). Three real policy families now exist:
`evaluation.policies.fixed` (`FixedCheapPolicy`/`FixedExpensivePolicy`/
`FixedEvenSplitPolicy`), `evaluation.policies.heuristic.HeuristicAdaptivePolicy`
(four ablation axes as constructor flags — one class, not four near-duplicates), and
`evaluation.policies.learned.LearnedRoutingPolicy` (scikit-learn logistic regression +
isotonic calibration, with an explicit `MIN_TRAINING_EXAMPLES` check that is expected
to not be met given only 5 golden scenarios — reported as such, not routed around).
`evaluation.calibration` (Brier score, reliability bins) exists to validate
`Verifier.verify`'s self-reported `confidence` rather than trust it, per
`RESEARCH_PLAN.md`'s explicit warning.

**A pre-existing fictional model id and an unverified price, found while wiring real
tiers**: `configs/models/registry.yaml`'s `gpt-6.2-astra` was not a real OpenAI model
id (confirmed against the account's own `GET /v1/models`) — fixed to `gpt-5.4-mini`.
`claude-haiku-5-5`'s existing price (`$0.0008`/`$0.004` per 1k tokens) did not match
Anthropic's actual published pricing (`$0.0001`/`$0.0005` per 1k, fetched live from
`platform.claude.com/docs/en/about-claude/pricing` on this date) — fixed, and a new
`claude-opus-5-5` entry added with real fetched pricing, plus a `tiers:` map (`cheap:
llama3.2:3b`, `mid: claude-haiku-5-5`, `capable: claude-opus-5-5`).

`scripts/run_research_experiments.py` (dry-run by default; `--execute` required for
real, billed hosted-tier calls — smoke-tested in dry-run mode, prints the real planned
run count: 99 runs, 84 touching a hosted tier, for the default 3 repetitions) and
`scripts/analyze_research_experiments.py` (bootstrap CIs only where `n` supports them,
Pareto frontier, paired per-scenario deltas, per-ablation deltas, plots, `REPORT.md` —
smoke-tested end-to-end against synthetic data) exist but have not been run for real:
that requires real money against the now-configured OpenAI/Anthropic accounts, and is
explicitly gated on the user's go-ahead rather than assumed.

**Also fixed along the way**: two pre-existing tests silently drifted out of sync with
Protocol signature changes made earlier this session (`test_runner.py`'s mock flagd
config still used `"on"` for `cartFailure`; `test_protocols.py`'s `BudgetController`/
`EvaluationMetric` fakes still used the pre-Phase-11/pre-Phase-10 signatures) — both
still passed at runtime (Python `Protocol` `isinstance` checks only match method
names, not signatures, and `tests/` is outside `mypy`'s `packages` config), so neither
was caught by `make check` until read closely. Fixed both; `make check` (ruff, format,
`mypy --strict` over `src/`, 622 tests) is clean.

**Infra introduced**: `redis` (Phase 9, real pub/sub), `numpy`/`scipy`/`scikit-learn`/
`matplotlib` (Phase 11 — bootstrap CIs, the learned policy, and plots respectively).

**Docs**: `docs/OBSERVABILITY.md` (new), `docs/RESEARCH_PLAN.md` (evaluation-set
size/composition and dev/test split filled in), `docs/ROADMAP.md`, `docs/
ARCHITECTURE.md` (Sections 2, 3, 8), `experiments/README.md` (stale "Phase 9"
reference corrected to "Phase 11") all updated. `docs/RESEARCH_RESULTS.md` is
deliberately not yet written — per `RESEARCH_PLAN.md`'s own honesty commitment #1, no
benchmark number exists until the real sweep actually runs.

## 2026-12-03 — Phase 12: Polished application & observability dashboard

**Scope note**: the user's second pasted request this session (informally "Phase 10"
in their own count) matched no existing canonical phase — a versioned FastAPI
surface, an auth mechanism (confirmed with the user: a single static API key,
fail-closed if unset), and a 10-page Next.js dashboard. Registered and built as a
pure append, canonical Phase 12.

Built `src/agentforge/api/v1/*` (agent tasks, event streaming, retrieval, data
sources, memory, tools, benchmarks, evaluations, models) as thin wrappers over the
existing `agents.sdk`/`retrieval`/`memory`/`tools`/`evaluation` entry points, plus
`src/agentforge/api/auth.py` and a new `frontend/` (Next.js 16, TypeScript) covering
all 10 requested page concepts across 9 routes. 38 new backend unit tests across
9 router test files, 6 new live integration tests against real Postgres/Redis
(`tests/integration/test_api_live.py`), and 28 Vitest/RTL frontend tests, all
passing. `make check` (ruff, format, `mypy --strict`, 669 tests) clean; frontend
`npm run build`/`lint`/`test` clean.

**A real, previously-unknown engine bug found live, not in a test**: ran a real
incident-investigation task through the new API against real local `llama3.2:3b`.
The model's planner failed (a known, already-documented `llama3.2:3b` reliability
issue — it named a null tool for a step), raising `PlanningError` — but
`AgentOrchestrator._run()` had no exception handling around `strategy.run(...)` at
all, so the checkpointed `AgentState` was left stuck at whatever was last saved
(`status: "running"`, zero plan steps) forever. A direct CLI caller would still see
the crash traceback; the new API's poller (and any future `resume`) saw nothing
wrong — a task silently stuck running forever. This almost certainly predates Phase
12 (nothing about `_run`'s exception handling is new), but only became obviously
harmful once a poll-based caller existed to observe it. Fixed:
`agents/orchestrator.py::_run` now catches `(AgentForgeError, TimeoutError)`,
persists a real `"failed"` terminal state, emits a `task_failed` event, then
re-raises — so every caller sees the run actually ended, not just the one that
happened to be watching the traceback. Verified live: restarted the real API,
created a fresh real task, confirmed `status` became `"failed"` (not stuck
`"running"`) with a `task_failed` event carrying the real crash summary. Regression
test added: `tests/unit/agents/test_orchestrator.py` — the first dedicated
`AgentOrchestrator` unit-test file in the codebase (no `AgentOrchestrator`-specific
test existed before this).

**An open-source-release-readiness pass** (prompted by the user's explicit request to
check the whole project for a public release) found and fixed one real packaging
bug: `frontend/.gitignore`'s blanket `.env*` pattern was silently also excluding
`frontend/.env.example` — the one env file meant to be committed. Fixed by adding
`!.env.example`, matching the root `.gitignore`'s existing exception for the same
file. No secrets, credentials, or other tracked build artifacts were found. Two
other checked-in docs (`AGENTS.md`, `README.md`) still claimed "Phases 9, 10, 11 not
started" — stale since those phases' own entries above — corrected to match this
file and `docs/ROADMAP.md`'s phase table.

**Not done, and said plainly rather than implied**: the planned visual
click-through of the rendered dashboard UI in a real browser did not happen (the
Chrome browser extension used for that was not connected in this environment).
Frontend verification instead rests on: automated Vitest/RTL tests, `next build`'s
own SSR output (confirmed it renders real loading/error states, not a crash), and
direct `curl` checks of every `/v1/*` route returning real (non-mocked) data — a
narrower standard than an actual visual walkthrough.

**Deliberately scoped out, not invented**: `GET /v1/benchmarks/runs/{run_id}` from
the original plan was dropped as redundant with the already-existing `/v1/agent-
tasks/{id}` + `/v1/evaluations/{scenario_id}`. The Tool Inspector page is scoped to
definitions + an ad-hoc "try it now" invoke, not historical cross-task invocation
browsing (`InvocationStore` is in-memory/per-process only). The "recent tasks" list
on the Overview page is client-side `localStorage` only, since there is no `GET
/v1/agent-tasks` list-all backend route.

**Infra introduced**: none new on the backend (reuses existing Postgres/Redis/
Qdrant); `frontend/` adds a Node 20+/Next.js toolchain and a new `frontend` Docker
Compose service.

**Docs**: `docs/ROADMAP.md` (status row), `docs/ARCHITECTURE.md` (Sections 1, 3, 8),
`README.md` (Dashboard section, Commands table, project layout), `AGENTS.md`
(stale phase-status line) all updated.
