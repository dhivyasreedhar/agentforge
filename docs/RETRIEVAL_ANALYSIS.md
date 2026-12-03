# Retrieval Infrastructure: Analysis, Benchmarks, and Tradeoffs

Every number in this document comes from actually running `agentforge kb index` and
`agentforge kb benchmark` against the real chunks the chunking subsystem produced
from the five sources the ingestion pipeline ingested, and against the hand-verified
query set in
`configs/eval/retrieval_queries.yaml`. Reproduce with:

```bash
docker compose --profile infra up -d qdrant   # or omit --qdrant-path below for an
                                                # embedded-local store, no server needed
export QDRANT_URL=http://localhost:6333
uv run agentforge kb index --all
uv run agentforge kb benchmark --k 5
```

## What was built

- **Embedding provider abstraction** (`ingestion/embedding/providers.py`): `fastembed`-backed
  local dense (`BAAI/bge-small-en-v1.5`, 384-dim), sparse/BM25 (`Qdrant/bm25`), and
  cross-encoder (`Xenova/ms-marco-MiniLM-L-6-v2`) providers — all ONNX-based, no `torch`
  dependency. A `HostedEmbeddingProvider` (OpenAI-Embeddings-API-compatible) is implemented
  for real but **unexercised against a live endpoint this session** — no API key was
  configured in this environment; stated honestly rather than claimed as tested.
- **Qdrant indexing** (`ingestion/embedding/indexer.py`, `qdrant_schema.py`): one collection,
  named dense + named sparse vectors per point, batch embedding with a sqlite embedding
  cache, incremental re-indexing, and index version tracking.
- **Eight retrieval strategies** (`retrieval/`): dense, sparse, hybrid (client-side
  Reciprocal Rank Fusion), metadata-filtered, cross-encoder reranking, parent-child,
  query decomposition, and bounded multi-hop — every one a real implementation against a
  real Qdrant collection, not a stub.
- **`RetrievalResult`** (`core/models.py`): chunk content, full provenance (document id,
  source location + revision), every score a strategy can produce (dense/sparse/fused/
  rerank), and retrieval metadata (strategy, rank, hop, parent/child links) — replaces the
  original design sketch `RetrievedChunk`, which was never implemented.
- **Context assembler** (`retrieval/context_assembler.py`): token-budgeted evidence
  selection with two-layer redundancy removal (exact content-hash duplicates, and
  semantic near-duplicates via the embedding cache's already-computed vectors) and
  preserved citations.
- **Evaluation** (`retrieval/evaluation.py`): Recall@K, MRR, nDCG@K (binary relevance,
  standard formulas) against **20 hand-verified queries** (`configs/eval/retrieval_queries.yaml`)
  — every `relevant_chunk_ids` entry was checked by reading the actual chunk content
  before being recorded, never generated or "verified" by an LLM. 18 real queries across
  3 sources' real technical content, plus 2 deliberately irrelevant queries (empty
  ground truth) to exercise the no-false-positive path.
- **CLI**: `agentforge kb {index,query,benchmark}`.

## Real benchmark results

Indexed all five already-ingested, already-chunked sources' default-strategy chunks (1,246 chunks total) into one
Qdrant collection, then ran all 20 hand-verified queries against six strategies, `k=5`.
Run twice — once against an embedded-local Qdrant store, once against a real
`qdrant/qdrant:v1.20.2` server via `docker compose` — with consistent results:

| Strategy | Recall@5 | MRR | nDCG@5 | Latency p50 | Latency p90 | Latency p99 |
|---|---|---|---|---|---|---|
| dense | 0.825 | 0.708 | 0.735 | 5.3ms | 7.0ms | 7.8ms |
| sparse | 0.550 | 0.525 | 0.520 | 4.9ms | 5.1ms | 5.2ms |
| hybrid (RRF) | 0.825 | 0.597 | 0.648 | 10.7ms | 14.7ms | 15.5ms |
| **reranked** | **0.850** | **0.742** | **0.766** | 1116.4ms | 1679.6ms | 1732.6ms |
| query decomposition | 0.825 | 0.606 | 0.662 | 18.1ms | 61.5ms | 104.4ms |
| multi-hop | 0.775 | 0.629 | 0.655 | 22.0ms | 25.6ms | 29.7ms |

(Real server run, `qdrant/qdrant:v1.20.2`, same 20 queries: dense 0.825/0.708/0.735,
sparse 0.550/0.525/0.520, hybrid 0.825/0.597/0.648, reranked 0.850/0.742/0.766,
query-decomposition 0.825/0.606/0.662, multi-hop 0.775/0.629/0.655 — identical to the
embedded-local numbers to three decimal places, confirming the retrieval logic behaves
the same against both backends.)

### A real, non-obvious finding: hybrid RRF did not beat dense-only on MRR or nDCG here

Dense-only and hybrid tie on Recall@5 (0.825), but **hybrid's MRR (0.597) is lower than
dense alone (0.708)**. This is not a bug — it's what you get when you fuse a strong
ranker (dense) with a comparatively weak one (sparse: 0.525 MRR alone) via RRF: sparse's
noisier top results pull some genuinely-relevant dense hits down in the fused ranking
rather than reinforcing them. On this corpus (short, prose-heavy technical documentation
sections, not keyword-dense logs or code), BM25 alone is a weaker signal than the dense
embedding, so naive RRF fusion of the two can *underperform* the better single signal on
rank-sensitive metrics (MRR, nDCG) even while matching it on a less rank-sensitive one
(Recall@K). This is reported as the real, measured result on this specific eval set —
not a general claim about hybrid retrieval, and not papered over because it doesn't match
the "hybrid is always better" intuition.

### Reranking wins on every metric, at a real, large latency cost

Cross-encoder reranking gives the best Recall@5/MRR/nDCG of all six strategies — and
costs **~100–200x the latency** of any non-reranking strategy (1.1s p50 vs. 5–20ms).
That's the real cost of a cross-encoder forward pass per candidate (candidate pool =
`k * rerank_candidate_multiplier`, default 4, so 20 candidates scored per query here) on
CPU with no batching optimization beyond what `fastembed`'s ONNX runtime does natively.
Worth it when answer quality matters more than sub-second latency; not worth it inside a
tight interactive loop without further optimization (smaller candidate pool, a smaller/
faster reranker model, or GPU inference — none of which were tried this session).

### Indexing throughput: cold vs. warm is a ~300x difference, and that's expected

- **Cold** (first-ever embedding of new content, real `BAAI/bge-small-en-v1.5` CPU
  inference): **7.8–8.4 chunks/second**, measured indexing `danluu-post-mortems` (73
  chunks, 8.72s) and `loghub-linux-sample` (659 chunks, 84.43s) for the first time in a
  single warmed-up process (model loaded once, not per-source).
- **Warm** (embedding cache hit — re-indexing unchanged content, e.g. after a Qdrant
  store reset): **970–2,984 chunks/second** — at this point the cost is just Qdrant
  upsert + a fresh (uncached — only dense vectors are cached) sparse BM25 pass, both of
  which are cheap compared to a neural forward pass.

This ~300x gap is the entire point of the embedding cache: real content churn between
runs is usually small, so most re-indexing work should be warm-speed, not cold-speed.

### Memory

Peak RSS (`resource.getrusage`, macOS-corrected) during indexing: **383–1,347MB**,
dominated by the ONNX Runtime sessions for three loaded models (dense + sparse +
cross-encoder, the last loaded even for pure indexing since `kb benchmark` loads the full
stack) plus Python/pytest overhead. Peak during the 20-query, 6-strategy benchmark run:
**1,339.7MB**. Not optimized or profiled further this session — reported as measured,
not minimized.

### Storage

`data/index/` (sqlite embedding cache + manifest + version file) for the full five-source
corpus: **2.9MB**. The Qdrant collection itself (1,246 points, two named vectors each —
384-dim dense + sparse) was not separately measured by disk size this session (embedded
mode stores it alongside the process; the real server stores it in a docker volume) —
flagged as unmeasured rather than estimated.

## Real bugs found and fixed while testing this subsystem

1. **Manifest/Qdrant-store correctness bug.** The first version of the indexer skipped
   the Qdrant *upsert* itself for any chunk the on-disk manifest already considered
   unchanged. That's only correct if the manifest and the specific Qdrant store it was
   built against are the same pair. Verified the bug for real: pointed the indexer at a
   **fresh, empty** Qdrant store while reusing an old manifest — the store ended up with
   0 of the chunks the manifest considered "already indexed." Fixed by decoupling the two
   concerns: every discovered chunk is now always upserted (cheap, idempotent); only the
   expensive dense-embedding call is skipped on a cache hit. Regression-tested in
   `tests/unit/ingestion/embedding/test_indexer.py::test_indexing_into_a_fresh_qdrant_store_with_a_stale_manifest_still_upserts`.
2. **Intra-batch duplicate-content re-embedding.** Two chunks with byte-identical content
   in the *same* indexing batch both missed the persisted embedding cache (neither was in
   it yet) and triggered two separate real embed calls instead of one. Fixed by
   deduplicating by content hash within a batch before calling the embedder — relevant
   given the request's own "duplicate documents" test scenario is a real, not synthetic,
   concern (e.g. a repeated license header across many ingested files).
3. **Qdrant image/client version mismatch.** `docker-compose.yml` had pinned
   `qdrant/qdrant:v1.11.0` from the original code scaffold, before this work chose
   `qdrant-client==1.20.0`. Running against the old server produced a real
   compatibility warning. Fixed by bumping
   the compose image to `v1.20.2` (same major.minor as the client) — verified the warning
   disappears and indexing/querying both work correctly against the updated server.

## Limitations and tradeoffs, reported honestly

- **Query decomposition and multi-hop are rule-based, not LLM-based.** This codebase had
  no `ModelProvider` implementation yet when these were built — decomposition splits on
  conjunctions/sentence punctuation; multi-hop extracts capitalized/snake_case follow-up
  terms from hop-1 results. These are real, working implementations of real techniques,
  with a real ceiling: a genuine model-driven decomposition/follow-up would handle far
  more question structures than "A and B" or "A? B?". Multi-hop's Recall@5 (0.775) was
  in fact the *lowest* of all six strategies on this eval set — consistent with its
  heuristic follow-up terms sometimes pulling the query away from the original intent
  rather than refining it; reported as a real, not-great result, not hidden.
- **`HostedEmbeddingProvider` is implemented but untested against a live API** — no
  hosted embedding API key was available in this environment this session.
- **`ParentChildRetriever` only covers markdown/HTML and Python parents**, inherited
  directly from the chunking subsystem's own `parent_child` strategy scope — not
  extended here.
- **Qdrant collection disk usage wasn't separately measured.** `data/index/`'s 2.9MB
  covers the embedding cache/manifest/version file only, not Qdrant's own storage.
- **Reranking's ~100-200x latency cost is real and unoptimized** — no smaller reranker
  model, no GPU, no batching strategy beyond `fastembed`'s own ONNX defaults were tried.
- **The benchmark's 20-query eval set is small.** Real per-strategy numbers above are
  honest, but 20 queries (18 substantive + 2 deliberately-irrelevant) is enough to see a
  real, reproducible signal (the hybrid-vs-dense MRR gap reproduced identically across
  both embedded-local and real-server runs) but not enough to claim statistical
  significance between closely-scored strategies.
- **`httpx`'s request-level logging is verbose against a real Qdrant server** (every
  PUT/GET logged at INFO), making piped CLI output need ANSI-code stripping to parse as
  clean JSON in a terminal — a real rough edge hit while testing, not yet cleaned up
  (e.g. by configuring `httpx`'s logger level down in `core.logging`).
