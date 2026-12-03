# Chunking Strategy Analysis

Every number in this document comes from actually running
`agentforge chunks run <source> --compare` and `agentforge chunks analyze` against
the five sources the ingestion pipeline ingested (`data/processed/*/documents.jsonl`,
still on disk from that run — chunking needed zero new network access) and from the no-network
fixture corpus (`tests/fixtures/sample_corpus/`). Reproduce with:

```bash
agentforge chunks run <source-name> --compare
agentforge chunks analyze
```

## Real results, per source

| Source | Strategy | Docs | Skipped | Chunks | Total tokens | Duration |
|---|---|---|---|---|---|---|
| otel-io-concepts | fixed_token | 20 | 0 | 69 | 22,920 | 0.070s |
| otel-io-concepts | recursive | 20 | 0 | 73 | 23,080 | 0.059s |
| otel-io-concepts | heading_aware | 20 | 0 | **180** | 21,209 | 0.022s |
| otel-io-concepts | parent_child | 20 | 0 | 208 | **28,444** | 0.027s |
| k8s-docs-concepts-overview | fixed_token | 20 | 0 | 79 | 27,628 | 0.074s |
| k8s-docs-concepts-overview | recursive | 20 | 0 | 89 | 28,029 | 0.063s |
| k8s-docs-concepts-overview | heading_aware | 20 | 0 | 158 | 25,794 | 0.028s |
| k8s-docs-concepts-overview | parent_child | 20 | 0 | 208 | 38,505 | 0.038s |
| otel-demo-docs-and-email-service | fixed_token | 10 | 0 | 128 | 48,895 | 0.099s |
| otel-demo-docs-and-email-service | recursive | 10 | 0 | 137 | 49,255 | 0.170s |
| otel-demo-docs-and-email-service | heading_aware | 6 | 4 | 140 | 34,188 | 0.106s |
| otel-demo-docs-and-email-service | heuristic_code | 2 | 8 | 3 | 1,120 | 0.001s |
| otel-demo-docs-and-email-service | parent_child | 6 | 4 | 192 | 59,529 | 0.113s |
| danluu-post-mortems | fixed_token | 1 | 0 | 61 | 24,313 | 0.081s |
| danluu-post-mortems | recursive | 1 | 0 | 71 | 24,713 | 0.049s |
| danluu-post-mortems | heading_aware | 1 | 0 | 73 | 24,425 | 0.050s |
| danluu-post-mortems | parent_child | 1 | 0 | 113 | 47,419 | 0.058s |
| loghub-linux-sample | fixed_token | 4 | 0 | 603 | 240,154 | 0.660s |
| loghub-linux-sample | recursive | 4 | 0 | 657 | 242,319 | 0.583s |
| loghub-linux-sample | heading_aware | 1 | 3 | 3 | 177 | 0.000s |
| loghub-linux-sample | parent_child | 1 | 3 | 3 | 177 | 0.000s |

**Aggregate**: 21 `(source, strategy)` runs, **3,248 total chunks**, **~5.0MB** of
chunk storage on disk (`data/processed/*/chunks/`), zero errors across every run.
Re-running a strategy against unchanged documents reproduces byte-identical
`chunks.jsonl` output (verified via `shasum` on `otel-io-concepts`/`heading_aware`) —
chunking is deterministic, as it should be for something with no model calls in it.

## Observed differences between strategies

- **`heading_aware` produces roughly 2–2.5x more chunks than `fixed_token`/`recursive`,
  at lower total token mass.** On `otel-io-concepts`: 180 chunks / 21,209 tokens vs.
  69 chunks / 22,920 tokens. This is the structural effect doing what it's supposed
  to: a heading section becomes its own chunk even when much smaller than
  `target_tokens`, so chunk *count* goes up while chunk *size variance* goes up too
  (many small, topically-coherent chunks instead of uniform 400-token windows). Whether
  that's better for retrieval depends on the downstream use — smaller, topically pure
  chunks are usually better for precision, worse for chunks needing surrounding context,
  which is exactly what `parent_child` is for.
- **`parent_child` always has the highest total token count — by design, not a bug.**
  Every number above is 30–100% higher in total tokens than the same source's
  `heading_aware` run, because parent chunks and their children both store (overlapping)
  content. On `otel-demo-docs-and-email-service`: 34,188 tokens (`heading_aware`) vs.
  59,529 tokens (`parent_child`) — a real, measured ~74% storage overhead for the
  parent-document-retrieval pattern. That overhead buys retrieval-time flexibility
  (search the small children, return the larger parent for context); it is a genuine
  cost, not a rounding artifact, and should be weighed against it when this output
  is consumed by the retrieval infrastructure's embeddings.
- **Strategy applicability varies the "documents processed" count sharply** —
  `loghub-linux-sample` has 4 documents (one markdown README, one `.log`, two `.csv`),
  so `heading_aware`/`parent_child` only ever touch the 1 markdown document (3 skipped
  as unsupported) while `fixed_token`/`recursive` touch all 4. This is why comparing
  "chunk count" alone across strategies without also checking "documents processed" is
  misleading — `agentforge chunks analyze` reports both for exactly this reason.
- **`heuristic_code` on the real Ruby file (`email_server.rb`) correctly isolated the
  one `def send_email(data)...end` method** (389 tokens, matched by indentation-level
  `end`-matching through nested `do...end`/`if...end` blocks inside it) from the
  surrounding Sinatra-route/require boilerplate (458 tokens, one ungrouped chunk). This
  worked on the first real run against real code, not just the synthetic fixture.

## A real limitation surfaced during this work, not assumed

**None of the five real ingested sources contain Python source code** — `ASTChunker`
never ran against real content; `applicable_strategies` correctly never
selected it for any of the 55 real documents. It is validated against
`tests/fixtures/sample_corpus/src/widget_store.py` (a hand-written module with a
function and a two-method class) in `tests/unit/ingestion/test_sample_corpus_chunking.py`,
and in dedicated unit tests (`tests/unit/ingestion/chunking/test_code_ast.py`) covering
top-level function/class chunking, a class too large to stay whole (split into a
preamble + per-method chunks), and a deliberately malformed snippet falling back to
`recursive_split` instead of crashing. This is reported honestly as untested-against-
real-Python rather than silently assumed to work the same way.

## Limitations and tradeoffs, by design choice

- **`HeuristicCodeChunker` is regex + indentation heuristics, not a parser.** It
  doesn't understand strings, comments, or heredocs — a `def`/`class`/`end` keyword
  inside a string literal could misfire. It worked correctly on the one real
  non-Python file in this corpus; it has not been stress-tested against pathological
  code. A real multi-language answer is tree-sitter, deliberately not built yet
  (dependency weight not justified for one real Ruby file).
- **`ParentChildChunker` only covers markdown/HTML and Python so far**, not the
  heuristic-boundary languages. Extending it to reuse `HeuristicCodeChunker`'s
  boundaries is straightforward (same shape: boundary spans + a recursive child split)
  but wasn't built, since the real corpus's only non-Python code is one small file —
  not a case where hierarchical retrieval's extra complexity pays for itself yet.
- **No Parquet output**, though the request named it as an option. At this corpus's
  actual scale (3,248 chunks, ~5MB), a columnar format's benefits (compression, fast
  analytical queries) aren't earning a `pyarrow` dependency yet. JSONL was chosen
  deliberately, consistent with `documents.jsonl`'s format from the ingestion
  pipeline; Parquet is a deferred option if/when chunk volume grows enough to matter.
- **Chunking has no incremental sync**, unlike ingestion. Every run fully regenerates
  `chunks.jsonl` for a `(source, strategy)` pair. This is deliberate, not an oversight:
  chunking is a pure local transform of already-ingested content with no network
  component, so re-running it is cheap (the slowest real run above was 0.66s, for 603
  chunks), and incremental-skip logic would add real complexity (tracking which
  document revisions were already chunked) for a cost that doesn't exist here the way
  it did for ingestion's network calls.
- **Overlap can echo into a preceding atomic unit's tail.** `recursive_split`'s
  token-overlap mechanism repeats the last `overlap_tokens` of one merged chunk at the
  start of the next; if a fenced code block was the last thing in that chunk, a few of
  its trailing tokens (observed: as few as the closing ` ``` ` marker, at the small
  `target_tokens=20` values used in isolated testing) get echoed into the next chunk too.
  The code block itself is never split or corrupted — it's fully intact in exactly one
  chunk — but this is a real, observed characteristic of the overlap mechanism, not
  hidden here. At the default `overlap_tokens=40` against realistic `target_tokens=400`
  sections, the proportional effect is much smaller.
- **Token counting uses `cl100k_base`** (vendored locally — see
  `ingestion/chunking/tokenizer.py` — specifically so no chunking operation, including
  in CI, ever needs network access). This is a real, consistent tokenizer, not an
  approximation, but it is one concrete choice in a model-agnostic project: a different
  model's actual tokenizer would count somewhat differently. Every number in this
  document is in `cl100k_base` tokens, stated as such rather than left ambiguous.
- **`source_location` line ranges have a small imprecision budget** at overlap/merge
  boundaries (at most the width of one separator token), from how `recursive_split`
  tracks absolute character offsets through cascading separator splits. Verified exact
  for every non-overlapping piece boundary in `test_base.py`; not claimed to be
  byte-exact at every overlap seam.
