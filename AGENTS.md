# AgentForge

A model-agnostic framework for building, running, and evaluating autonomous LLM
agents (reference application: incident investigation against the OpenTelemetry
Demo; research contribution: adaptive budget-aware agent execution). See
`README.md` for setup and `docs/ARCHITECTURE.md` / `docs/ROADMAP.md` for design and
current status — status is Phases 0–10 done and Phase 12 (polished application &
observability dashboard) done, as of this writing; Phase 11 (adaptive budget-aware
execution) has its implementation done but the empirical comparison not yet run;
Phases beyond 12 not started.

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
  `Protocol` interfaces. See `docs/ARCHITECTURE.md` Section 3 for the full list of
  narrow, documented exceptions (structural protocols shaped to match a real class
  exactly — `ToolCatalog`/`ToolExecutorProtocol`/`MemoryWriter`; generic-utility reuse
  of the tokenizer/embedding provider; `retrieval`'s and `memory`'s own, separately-
  schemaed Qdrant collections) — never add a new cross-package import without naming
  it there the same way.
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
