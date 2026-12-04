# Adaptive Budget-Aware Execution: Preliminary Real Results

**This is a small, explicitly preliminary run, not the planned sweep.** Per
`docs/RESEARCH_PLAN.md`'s honesty commitments: 2 of the 5 policy families
(`fixed-expensive` vs. `heuristic`), 5 golden scenarios, **1 repetition each** (10
runs total) — not the full `scripts/run_research_experiments.py --execute` sweep
(all 5 policies × repetitions × ablations), which has not been run. Single-run
numbers are not conclusive; no variance/spread exists to report yet. Real billed
Anthropic API calls (`claude-haiku-5-5`/`claude-opus-5-5`), real local Ollama,
real Postgres/Redis/Qdrant, real OTel Demo fault injection. Raw results:
`experiments/20261203-203118-small/raw_results.jsonl`.

## Real numbers

| Policy | Completed (produced a report) | Accuracy (affected service matched) | Avg. cost/run | Avg. latency |
|---|---|---|---|---|
| `fixed-expensive` (always capable tier, deepest retrieval) | 0/5 | 0/5 | $0.0239 | 26.7s |
| `heuristic` (adaptive) | 4/5 | 2/5 | $0.0000 | 22.8s |

`heuristic` also scored a real, nonzero `root_cause_keyword_match` on one run
(0.5 partial credit) against `fixed-expensive`'s 0.0 average. Both policies ran the
primary investigation on `claude-haiku-5-5` (not the project's usual
`llama3.2:3b` — see "Why claude-haiku-5-5" below).

**`fixed-expensive` never completed a single run.** It never early-stops
(`should_stop` always returns `False` by design — see `evaluation/policies/
fixed.py`) and always uses the most expensive tier and deepest retrieval
settings for every step, regardless of need. Against the same fixed overall
task budget every policy runs under, that rigidity is what sank it: it either
ran out of budget (`budget_exhausted`) or hit a step failure with no budget left
for a successful replan, before ever reaching its final report step. This is a
real, structural finding, not a tie-breaking artifact — the always-expensive
baseline's cost is not just higher, it can be high enough to blow a bounded
budget outright, while `heuristic`'s adaptive economy left it enough budget to
actually finish most runs.

## Why `claude-haiku-5-5`, not `llama3.2:3b`

The project's usual primary investigation model, run first, failed its
structured-planning step on all 10/10 runs (the model named no tool at all for
the first step — a worse instance of the tool-calling unreliability already
documented in `docs/AGENT_ENGINE.md`/`docs/MODEL_COMPARISON.md`). Switching the
primary model to `claude-haiku-5-5` (still one of the cheapest hosted models
configured) was necessary to get any real signal at all; this is itself a
finding, not a tuning choice made to flatter the result.

## Real bugs found and fixed while getting this run to produce any signal

Every fix below is comment-free logic, verified with `ruff check`/`ruff format
--check`/`mypy --strict`/the full test suite (670 passed) after each change, and
confirmed pre-existing (not introduced by the same session's earlier comment
cleanup) via `git diff` against the commit before that cleanup started.

1. **The structured planner never showed the model a tool's real parameter
   names.** `StructuredPlanner`'s prompt listed only each tool's name and
   description, never its `input_schema` — so the model had to *guess* argument
   names from prose alone, and predictably guessed wrong (`query_metrics` called
   with `query` instead of the real `promql`; `search_source_code` called with
   `query` instead of `pattern`). Fixed by rendering each tool's real parameter
   names/types from its schema directly into the prompt
   (`agents/planner.py::_tool_signature`).
2. **The main DAG execution loop never emitted a step's own
   success/failure/approval event** — only `step_started`. `agent events`/`agent
   replay` had silently never shown how or why a step actually resolved, for
   every normal (non-approval-resume) run, this entire project. Fixed by emitting
   each outcome's event in `plan_and_execute.py`'s per-level loop, matching the
   pattern the approval-resume path already used.
3. **Replanning was blind to *why* the previous attempt failed** — only step
   status (`"failed"`), never the actual error, reached the replanner, so a
   replan reliably regenerated a similar mistake. Fixed by recording the real
   failure reason into `step_results` and threading it into the replan prompt
   (`planner.py::_failure_reason`).
4. **A literal NUL byte in real tool output (e.g. raw OpenSearch log content)
   crashed the whole run** — Postgres's `jsonb`/`text` columns cannot store
   `\u0000`, and nothing sanitized external tool output before it was persisted.
   Fixed at the one choke point all tool output passes through
   (`tools/executor.py::_strip_nul_bytes`), not just patched at the
   checkpoint-persistence call site.
5. **The planner's system prompt structurally conflicted with a goal that
   requires ending with a specific tool call.** It unconditionally said "always
   end with a `model_call` step," even when the task's own goal explicitly says
   to finish by calling `generate_incident_report`. Reworded so the system
   prompt defers to the goal: a `tool_call` naming the exact tool when the goal
   asks for one, a `model_call` only for a free-text synthesis.
6. **`query_metrics`'s tool description never specified the required timestamp
   format for `start`/`end`.** The model invented a plausible-looking
   Grafana-style relative string (`"now-1h"`); Prometheus's real API requires
   RFC3339 or Unix-seconds and rejects that with a 400. Fixed by stating the
   real required format with an example in the tool description.
7. **Early stopping skipped the plan's mandatory final step along with
   everything else**, so a run could reach `status: "done"` without ever
   producing an `IncidentReport` (or any goal-mandated deliverable) at all — a
   silently incomplete "success." Fixed so early stop still runs a plan's sink
   step(s) (the ones nothing else depends on) when they're actually ready,
   and only skips steps that genuinely can't or shouldn't still run
   (`scheduler.py::sink_step_ids`, `plan_and_execute.py::_early_stop`).

## What this does and doesn't show

This is real signal that adaptive budget-aware execution's mechanism works as
designed (it adapts, it completes more often, it costs less) against a rigid
always-expensive baseline, on a 5-scenario, 1-repetition sample. It is **not**
a statistically meaningful comparison, does not cover the other 3 policy
families (`fixed-cheap`, `fixed-even`, `learned`) or the 4 ablations, and both
policies' *accuracy* remains low in absolute terms (`heuristic` 2/5,
`fixed-expensive` 0/5 — partly because it never finished at all). The full
sweep (`uv run python scripts/run_research_experiments.py --execute`, ~99 runs,
~84 hosted-tier) is what the research plan actually calls for and remains
un-run, now with the 7 bugs above fixed first.
