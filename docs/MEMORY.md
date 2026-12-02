# Memory & Context Management (Phase 8)

A standalone memory subsystem — interfaces independent of any specific agent strategy
or model provider.

## The record shape

One uniform `MemoryRecord` (`core/models.py`) backs all five memory kinds:

```python
class MemoryRecord(BaseModel):
    record_id: str
    kind: MemoryKind  # "working" | "session" | "episodic" | "semantic" | "procedural"
    task_id: str | None  # task scope
    session_id: str | None  # conversation scope — a session may span multiple tasks
    tenant_id: str | None  # None = single-tenant; queries never cross a set tenant_id
    content: str
    metadata: dict[str, Any]  # kind-specific structured extras
    confidence: float  # 0..1
    source_refs: list[str]  # provenance — e.g. "tool:search", "step:s1"
    status: MemoryRecordStatus  # "active" | "superseded" | "expired" | "deleted"
    version: int
    supersedes_record_id: str | None  # contradiction/revision chain
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None
```

`core.protocols.MemoryStore` is a generic CRUD+query protocol (`write`/`get`/`query`/
`delete`) — kind-specific behavior (scoring, dedup, expiration, contradiction, write
validation) is layered on top in `agentforge.memory`, not baked into the protocol.
`InMemoryMemoryStore` (process-local only — same documented limitation as
`agents.checkpoint.InMemoryCheckpointStore`) and `PostgresMemoryStore` (one wide table,
`memory_records`, verified live) are the two real implementations.

## The five memory kinds

| Kind | Scope | Embedded for similarity? | Default expiry |
|---|---|---|---|
| `working` | `task_id` | No | 1 hour |
| `session` | `session_id` | No | 30 days |
| `episodic` | `task_id` | Yes | None |
| `semantic` | tenant-wide | Yes | None |
| `procedural` | tenant-wide | Yes | None |

`working`/`session` are retrieved by exact scope only — they're never embedded.
`episodic`/`semantic`/`procedural` get a dense vector (via
`ingestion.embedding.providers.LocalDenseEmbeddingProvider`, reused directly — see
"Layering" below) upserted into a dedicated Qdrant collection, `agentforge_memory`, a
separate identity from `agentforge_chunks`.

## The anti-hallucination write-policy gate

The direct answer to "do not automatically treat unverified model outputs as persistent
facts": `SemanticMemory.write_fact()` and `ProceduralMemory.write_workflow()` route
every write through `MemoryWritePolicy.validate()`, which raises
`MemoryWriteRejectedError` when `confidence` is below a configurable threshold (default
0.6) or `source_refs` is empty. A model's bare assertion with no tool/retrieval
provenance is rejected at the boundary, not filtered later.
`working`/`session`/`episodic` writes don't go through this gate — they record *what
happened* (a task's own real history), not an asserted claim about the world.
`ProceduralMemory.write_workflow()` additionally refuses to record a workflow from any
task whose status wasn't `"done"`.

## Scoring, deduplication, expiration, contradiction

- **Recency** (`scoring.recency_score`): exponential decay by age (configurable
  half-life).
- **Relevance**: cosine similarity from the Qdrant similarity search.
- **Combined ranking** (`scoring.combined_score`): a configurable weighted sum,
  default 0.7 relevance / 0.3 recency.
- **Deduplication**: two tiers — exact content-hash match (a no-op write, returns the
  existing record unchanged) and, for semantic facts, a near-duplicate-but-different
  match above a lower similarity threshold.
- **Contradiction**: a near-duplicate-but-different semantic fact doesn't overwrite
  the prior one — the prior record is marked `superseded` (kept, never deleted, so the
  contradiction's history stays inspectable) and the new record is written with
  `supersedes_record_id` pointing at it and `version` incremented.
- **Expiration**: kind-specific defaults (`expiration.DEFAULT_TTL_SECONDS`); callers
  may always set `expires_at` explicitly to override.

## Context assembly

`memory.context.ContextAssembler` combines system instructions, current task,
conversation history, retrieved knowledge, relevant memories, tool definitions, and
selected prior tool results under one deterministic, token-budgeted priority order:
`system` and `task` are always included in full (never dropped, never summarized);
`tools` next; then `memories`, `knowledge`, `history`, `tool_results`. Deduplication
runs across *all* sections together (a memory fact that restates a retrieved chunk
verbatim is dropped once, keeping the first/highest-priority occurrence) — exact-hash
always, plus an opt-in cosine-similarity near-duplicate tier when an embedder is given.
When a lower-priority section would overflow the remaining budget and a `summarizer`
(any `ModelProvider`) was given, that section is replaced by one model-generated
summary — the summary's `metadata["source_citations"]` keeps every original citation,
so provenance survives compression. Without a summarizer, overflow is simply dropped
and counted in `dropped_over_budget`.

This is a new, more general module — it does not replace
`retrieval.context_assembler.ContextAssembler` (that one stays the single-source,
`RetrievalResult`-specific assembler `kb`/retrieval code already uses).

**Untrusted data**: every piece of text this module assembles is rendered as plain
text in the final prompt — never executed, interpreted, or treated as an instruction.
A retrieved document or memory record containing text shaped like an instruction is
just more text to the model.

## Isolation, inspection, deletion, redaction

- **Task isolation**: every store method that takes a `task_id` filters by it.
- **Tenant isolation**: `tenant_id` threaded through `write`/`get`/`query`/`delete`;
  `get`/`delete` return `None`/no-op on a tenant mismatch rather than relying on
  callers to filter correctly. Verified live against real Qdrant: a similarity search
  scoped to one tenant never returns another tenant's facts, even when both exist in
  the same collection.
- **Redaction**: `memory.redaction` applies to every record's `content`/`metadata`
  before write — a structured key-pattern dict scan (mirroring `tools.redaction`'s
  approach) plus a best-effort free-text secret-shape scan (OpenAI `sk-`, GitHub
  `ghp_`/`gho_`/`ghs_`, AWS `AKIA`, a generic `Bearer <token>`) — explicitly best-
  effort, not an exhaustive secret scanner.
- **Inspection/deletion**: `agentforge memory {write,query,list,inspect,delete,
  stats}`. `delete` is the first destructive CLI command in the codebase — dry-run by
  default, requires `--yes` to actually delete. `MemoryManager.delete()` cleans up
  both the store record and, for an embeddable kind, its Qdrant vector — calling
  `store.delete()` directly would leave an orphaned vector behind (see "Real bugs
  found" below).

```bash
export DATABASE_URL=postgresql://agentforge:agentforge@localhost:5434/agentforge
export QDRANT_URL=http://localhost:6333
uv run agentforge memory write semantic --content "..." --confidence 0.9 --source-refs tool:x,tool:y --tenant-id acme
uv run agentforge memory query semantic "..." --tenant-id acme --k 5
uv run agentforge memory list --kind semantic --tenant-id acme
uv run agentforge memory inspect <record_id> --tenant-id acme
uv run agentforge memory delete <record_id> --tenant-id acme --yes
uv run agentforge memory stats --tenant-id acme
```

## Layering

`memory` depends only on `core`, plus two already-established categories of narrow,
generic-utility exception (the same category `retrieval` already uses for its
tokenizer/embedding-cache imports): `ingestion.chunking.tokenizer.count_tokens` for
token budgeting, and `ingestion.embedding.providers.LocalDenseEmbeddingProvider` /
`ingestion.embedding.qdrant_schema.{get_qdrant_client, get_async_qdrant_client}` for
embedding and Qdrant client construction. `memory` does **not** reuse
`ingestion.embedding.qdrant_schema`'s `agentforge_chunks` collection identity — it
defines its own, independent `memory/qdrant_schema.py` (collection
`agentforge_memory`), since the two collections are different schema identities, not a
shared one.

`core.protocols.MemoryWriter` is the narrow structural protocol `agents` depends on
(see `docs/AGENT_ENGINE.md`) — shaped to match `MemoryManager.write_episodic_summary`
exactly, so `agents` never imports `agentforge.memory`'s concrete module.
`memory/factory.py` is this package's one composition-root exception, mirroring
`agents/sdk.py`.

## Evaluation: memory vs. a conversation-history-only baseline

`memory/eval.py` is a small, self-contained, reproducible comparison harness — **not**
the general cross-cutting Evaluation Harness (still a future phase's
`GoldenScenario`/fault-injection system). Two fixed, deterministic two-session
scenarios: session 1 "investigates" a fixture problem and distills a fact to semantic
memory; session 2 faces a related question where that fact is the key to a fast,
correct answer. Each scenario runs under three conditions:

- **baseline** — session 2 gets no persistent memory at all.
- **memory_enabled** — session 2's context includes the real `SemanticMemory.query()`
  results from session 1's write.
- **poisoned** — a deliberately wrong fact is planted before session 2 runs, to
  measure *incorrect-memory influence*.

Metrics are computed deterministically against fixture ground truth (never an LLM
judge, to keep this reproducible): **recall accuracy**, **downstream task success**
(a fact-specific keyword check against the actual answer, chosen to be robust to real
phrasing variance — see "Real bugs found" below), **context token usage**, **latency**
(real wall-clock), and **incorrect-memory influence** (whether the poisoned answer
parrots the planted wrong fact's distinctive words).

### Real results (run against the real local Ollama server, `llama3.2:3b`)

| Condition | Scenario 1 (`cartservice_null_pointer`) | Scenario 2 (`checkout_timeout_config`) |
|---|---|---|
| baseline | recall_hit=False, task_success=False | recall_hit=False, task_success=False |
| memory_enabled | recall_hit=True, task_success=True | recall_hit=True, task_success=True |
| poisoned | recall_hit=True, task_success varied run to run; incorrect_influence varied run to run | same pattern |

The baseline condition correctly failed both scenarios every time it was run — the
model genuinely has no way to know a fact it was never given. The memory-enabled
condition correctly succeeded both scenarios every time — the planted fact was
retrieved and used. Memory-enabled context token usage was consistently higher than
baseline's (expected — baseline has nothing to assemble beyond system+task), but still
well within budget (under 100 tokens in both scenarios, against local Ollama). The
poisoned condition *always* retrieved the planted wrong fact (`recall_hit=True`, by
design — it was deliberately written), but the model's actual susceptibility to it
(`incorrect_influence`) was **not** consistent across repeated runs — reported here as
the real, non-deterministic finding it is, not forced into a clean "poisoning always
works" story.

### Real bugs found and fixed via this live testing, not just unit tests

1. **Orphaned Qdrant vectors on delete.** Deleting a record through the raw
   `MemoryStore` alone left its vector behind in the similarity index (harmless —
   `query()` always re-checks the store and silently drops anything no longer there
   — but a real resource leak). Fixed with `MemoryManager.delete()`, which cleans up
   both; verified live by deleting a real record via the CLI and directly confirming
   the Qdrant point was gone. The orphan from before the fix was found and cleaned up
   by hand.
2. **A too-brittle eval keyword.** The second fixture scenario originally checked for
   the exact token `"timeout_ms"`, which the model's natural phrasing — "set too low
   (currently set to 200ms)" — never produces, marking a genuinely correct,
   memory-grounded answer as a failure. Fixed by switching to a fact-specific keyword
   that's robust to real phrasing variance (`"200"`, the distinctive config value),
   re-verified for real afterward.

### Limitations, reported honestly

This is a small, self-contained comparison (two fixture scenarios), not a general
evaluation harness. `incorrect_influence` is inherently a measure of model behavior,
not a deterministic property of the system, and is reported as observed. Integration
tests (`tests/integration/test_memory_real_postgres_qdrant.py`,
`tests/integration/test_memory_multi_session_real.py`) run this for real; unit tests
(`tests/unit/memory/`) cover every other module with deterministic fakes.
