# AgentForge Data Flow

Status: **design only**, companion to `ARCHITECTURE.md`. Two flows: ingestion (offline/
on-demand) and investigation (online, per incident). Observability and the Evaluation
Harness are cross-cutting over both and are called out inline rather than drawn as a third
parallel flow.

## Ingestion flow

Triggered on-demand or periodically, independent of any live investigation. Populates the
stores that Retrieval and Memory read from at investigation time.

```mermaid
flowchart LR
    subgraph Source["OpenTelemetry Demo (source of truth — see DATA_SOURCES.md)"]
        REPO[Service source repo]
        TRACES[Trace backend - Jaeger]
        METRICS[Metrics backend - Prometheus]
        LOGS[Log backend - TBD, see DATA_SOURCES.md]
        DOCS[README / runbook docs]
    end

    LOADER[Loaders - one per source type]
    CHUNK[Chunker]
    EMBED[Embedder]
    LEXICAL[Lexical indexer]

    PG[(PostgreSQL: lineage, raw text, tsvector)]
    QD[(Qdrant: chunk embeddings)]

    REPO --> LOADER
    TRACES --> LOADER
    METRICS --> LOADER
    LOGS --> LOADER
    DOCS --> LOADER
    LOADER --> CHUNK
    CHUNK --> EMBED
    CHUNK --> LEXICAL
    EMBED --> QD
    LEXICAL --> PG
    CHUNK --> PG
```

Walkthrough:

1. **Loaders** — one per source type (source-code files, trace export, metric snapshot,
   log export, docs). Each loader's only job is "produce raw text + source metadata";
   it does not interpret content.
2. **Chunker** — splits loaded text into retrieval-sized units, tagged with `source`
   (e.g. `otel-demo/src/cartservice/main.go`, `trace:<trace_id>:span:<span_id>`) and
   written to Postgres as the lineage/raw-text record of truth for that chunk.
3. **Embedder** — produces a dense vector per chunk, written to Qdrant with the chunk's
   `source` and any filterable payload (service name, source type, timestamp) attached.
4. **Lexical indexer** — writes the same chunk text into a Postgres `tsvector` column, the
   lexical half of hybrid retrieval.

Nothing in this flow talks to the Orchestration Engine — ingestion is decoupled from any
specific investigation, matching Section 4 of `ARCHITECTURE.md`.

## Investigation flow

Triggered per incident. This is the flow the Budget Controller (the research contribution,
`RESEARCH_PLAN.md`) sits inside of.

```mermaid
sequenceDiagram
    actor User
    participant API as API Layer
    participant ORCH as Orchestration Engine
    participant PLAN as Planner
    participant BUDGET as Budget Controller
    participant TOOLS as Tool Registry
    participant RET as Hybrid Retrieval
    participant GW as Model Gateway
    participant MEM as Memory
    participant PG as PostgreSQL
    participant OBS as Observability

    User->>API: submit investigation(goal)
    API->>ORCH: create InvestigationRun
    ORCH->>PG: persist run (status=running)
    ORCH->>PLAN: plan(goal, evidence=[])
    PLAN-->>ORCH: initial Plan (DAG)
    ORCH->>OBS: emit run_started

    loop for each ready DAG node (concurrent where unblocked)
        ORCH->>BUDGET: allocate(run, node)
        BUDGET-->>ORCH: StepBudget (model tier, retrieval depth)
        ORCH->>OBS: emit node_started

        alt node needs evidence
            ORCH->>RET: retrieve(query, k=StepBudget.k)
            RET-->>ORCH: RetrievedChunk list (dense+lexical+reranked)
        end

        alt node needs a tool
            ORCH->>TOOLS: execute(tool_input)
            TOOLS-->>ORCH: ToolResult
        end

        ORCH->>GW: complete(prompt, model=StepBudget.model_tier)
        GW-->>ORCH: CompletionResponse (+ TokenUsage, CostEstimate, latency)
        ORCH->>BUDGET: record_spend(usage, cost, seconds)
        ORCH->>MEM: append_episodic(run_id, node result)
        ORCH->>PG: checkpoint (run_events append + run_state snapshot)
        ORCH->>OBS: emit node_finished

        opt new evidence changes the picture
            ORCH->>PLAN: replan(plan, new_evidence)
            PLAN-->>ORCH: revised Plan
        end
    end

    ORCH->>MEM: write_semantic(distilled facts)
    ORCH->>PG: persist final report (status=done|budget_exhausted|failed)
    ORCH->>OBS: emit run_finished
    API-->>User: report (+ any flagged gaps, per ARCHITECTURE.md Section 7)
```

Walkthrough, by subsystem boundary crossed:

1. **API → Orchestration**: the only entry point into the system; the API layer itself
   holds no business logic.
2. **Orchestration → Planner**: on run creation and again whenever accumulated evidence
   warrants a revision (`replan`). The Planner never executes anything itself.
3. **Orchestration → Budget Controller**: once per DAG node, before that node's work
   starts. The controller returns a `StepBudget` — which model tier to call, how deep to
   retrieve — given remaining run budget and the node's estimated value. This is the one
   place budget policy lives; see `RESEARCH_PLAN.md` for how it's evaluated.
4. **Orchestration → Retrieval / Tools / Model Gateway**: the actual work of a node. These
   three never call each other directly — the Orchestration Engine sequences them per node,
   which keeps each subsystem's boundary enforced (Retrieval doesn't know about Tools,
   Tools don't know about the Model Gateway).
5. **Orchestration → Memory**: every node's result is appended to the episodic record
   immediately; distilled semantic facts are written once, at run end. **Superseded by
   the real Phase 8 implementation**: this sketch's `append_episodic`/`write_semantic`
   signatures are the original Phase 0 design-only names — the real `MemoryStore` is a
   generic CRUD+query protocol, and `AgentOrchestrator` (Phase 4) writes exactly one
   episodic summary per task at terminal status via `MemoryManager.
   write_episodic_summary`, through the narrow `MemoryWriter` protocol, not every node's
   raw result. Semantic-fact distillation (a model deciding *what* to promote to a
   fact) stays a real `MemoryWritePolicy`-gated decision, not automatic per-node writes.
6. **Orchestration → PostgreSQL**: the checkpoint after every node (Section 6 of
   `ARCHITECTURE.md`) — both the append-only event and the `run_state` snapshot write.
7. **Orchestration → Observability**: structured events at run and node granularity,
   published for live streaming (Phase 9) and available immediately for free from
   `run_events` even before streaming exists.
8. **Final report**: assembled from the Plan's final state + episodic memory; any node
   that ended `failed`/`skipped`, or a `budget_exhausted` run status, is included in the
   report as an explicit gap — never silently dropped (`ARCHITECTURE.md` Section 7).

## Evaluation-harness flow (cross-cutting, summarized)

The Evaluation Harness (Phase 10) drives this same investigation flow, but: (a) the goal and
plan are seeded from a `GoldenScenario` whose ground-truth root cause was manufactured via
the feature-flag fault-injection tool (eval-mode-only, per `ARCHITECTURE.md` Section 8),
and (b) the final report is scored against that ground truth and recorded, rather than
just returned to a user. It reuses every subsystem above unchanged — it is a caller of the
investigation flow, not a parallel implementation of it.
