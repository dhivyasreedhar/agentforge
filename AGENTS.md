# AgentForge

A model-agnostic framework for building, running, and evaluating autonomous LLM
agents (reference application: incident investigation against the OpenTelemetry
Demo; research contribution: adaptive budget-aware agent execution). See
`README.md` for setup and `docs/ARCHITECTURE.md` / `docs/ROADMAP.md` for design and
current status — status is Phase 2 (universal tool execution framework), Phase 3
(model inference gateway), and Phase 7 (embeddings & hybrid RAG) done, as of this
writing; Phases 4–6 and 8–12 not started.

## Working in this repo

- Dependency management: `uv`. Python pinned to 3.12 (`.python-version`), not the
  system interpreter.
- Before proposing or making a change, read `docs/ROADMAP.md` to see what phase is
  current, and `docs/ARCHITECTURE.md` for the target design that phase builds
  toward. Don't implement a later phase's functionality early.
- Commands: `make check` (lint + format-check + typecheck + test) before calling
  anything done. Individual targets: `make lint`, `make typecheck`, `make test`. See
  `README.md` for the full list.
- `src/agentforge/core` is the only package other subpackages may depend on;
  subpackages don't depend on each other directly, only through `core`'s typed
  `Protocol` interfaces. See `docs/ARCHITECTURE.md` Section 3. One narrow, documented
  exception: `retrieval/` imports Qdrant collection/point-id constants from
  `ingestion/embedding/qdrant_schema.py` (both sides must agree on the same schema —
  infrastructure identity, not a swappable implementation) — see that file's docstring.
- Don't add dependencies, abstractions, or infrastructure (new DB clients, new
  frameworks) ahead of the phase that actually uses them — this project is
  deliberately built incrementally; see `docs/adr/` for the recorded decisions on
  why.
- Never fabricate benchmark numbers, test results, or facts about the
  OpenTelemetry Demo's internals. `docs/DATA_SOURCES.md` flags what's been verified
  vs. not; `docs/RESEARCH_PLAN.md` has binding honesty commitments for anything
  evaluation-related.

## Agent skills

### Issue tracker

Issues and specs live as markdown files under `.scratch/`. See `docs/agents/issue-tracker.md`.

### Domain docs

Single-context layout (root `GLOSSARY.md` + `docs/adr/`). See `docs/agents/domain.md`.
