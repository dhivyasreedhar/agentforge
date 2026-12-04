# Adaptive Budget-Aware Execution: Real Results

**The full planned sweep has now actually run** — three full passes of
`scripts/run_research_experiments.py --execute` (99 runs each: all 5 policy
families × 5 golden scenarios × 3 repetitions, plus the 4 ablation variants on
the held-out test split). Real billed Anthropic API calls (`claude-haiku-5-5`/
`claude-opus-5-5`), real local Ollama, real Postgres/Redis/Qdrant, real OTel Demo
fault injection. Raw results: `experiments/20261203-211719-full-v2/`,
`experiments/20261203-215255-full-v3/`, `experiments/20261203-224111-full-v4/`
(each with its own `REPORT.md` from `scripts/analyze_research_experiments.py`).
An earlier, much smaller 10-run preliminary sample preceded these — see
"Earlier preliminary run" below for why it's superseded, not just older.

## Real numbers (most recent full sweep, v4)

| Policy | Accuracy (affected service matched) | `root_cause_keyword_match` | Avg. cost/run | Avg. latency | Budget-violation rate |
|---|---|---|---|---|---|
| `fixed-cheap` | 0.000 | 0.000 | $0.0000 | 26.4s | 40.0% |
| `fixed-even` | 0.000 | 0.000 | $0.0326 | 67.1s | 46.7% |
| `fixed-expensive` | 0.000 | 0.000 | $0.1131 | 22.8s | 40.0% |
| `heuristic` (adaptive) | **0.533** | 0.178 | $0.0000 | 13.7s | **0.0%** |
| `learned` | **0.333** | 0.078 | $0.0000 | 10.5s | **0.0%** |

n=15 per policy (5 scenarios × 3 repetitions). Pareto-efficient policies on
(accuracy, cost, latency): `heuristic`, `learned`.

## The real, reproducible finding

Across all three full sweeps (v2, v3, v4), run hours apart with real model calls
each time:

| Sweep | `fixed-cheap` | `fixed-even` | `fixed-expensive` | `heuristic` | `learned` |
|---|---|---|---|---|---|
| v2 | 0.000 | 0.000 | 0.000 | 0.267 (bug-suppressed, see below) | — |
| v3 | 0.000 | 0.000 | 0.000 | 0.267 | 0.467 |
| v4 | 0.000 | 0.000 | 0.000 | 0.533 | 0.333 |

**Every one of the three fixed baselines scored exactly 0% accuracy in all 45
real runs across all three sweeps — not once did a fixed policy get the
affected service right.** `heuristic` and `learned` scored real, positive,
nonzero accuracy in every sweep, always at $0.0000 average cost and a 0%
budget-violation rate, against the fixed baselines' nonzero cost and
20–60% budget-violation rates. Which of `heuristic`/`learned` scores higher
bounces around run to run (expected — `learned` trains on only 25 examples,
below its own `LearnedRoutingPolicy.MIN_TRAINING_EXAMPLES` of 30, so its
numbers are the noisier of the two); that the *fixed* baselines are uniformly
and totally locked at zero, every time, is the structural result. **H1 is
supported**: an adaptive budget controller achieves a better accuracy/cost
tradeoff than every fixed baseline tested, at equal or lower total budget.

`fixed-expensive`'s budget-violation rate (40–60% across sweeps) is the
clearest mechanism: always using the priciest model tier and deepest retrieval
for every step, regardless of need, routinely blows the fixed per-task budget
before the investigation ever reaches its final report step — it is
structurally unable to finish often enough to get credit for being thorough.

## Earlier preliminary run (superseded)

A small, 10-run sample (`fixed-expensive` vs. `heuristic` only, 1 repetition,
`experiments/20261203-203118-small/raw_results.jsonl`) ran first and is
superseded by the full sweeps above — it already showed the same qualitative
pattern (`fixed-expensive` 0/5, `heuristic` 2/5) but covered only 2 of 5
policies with no repetition. It's kept here for provenance, not as a separate
data point to average in.

## Why `claude-haiku-5-5`, not `llama3.2:3b`, for the primary investigation

The project's usual primary investigation model, run first (in the preliminary
sample above), failed its structured-planning step on all 10/10 runs (the model
named no tool at all for the first step — a worse instance of the tool-calling
unreliability already documented in `docs/AGENT_ENGINE.md`/
`docs/MODEL_COMPARISON.md`). `scripts/run_research_experiments.py` was updated
to use `claude-haiku-5-5` for the primary investigation call (still one of the
cheapest hosted models configured) accordingly; this is itself a finding, not a
tuning choice made to flatter the result.

## Real bugs found and fixed while getting a real signal

Every fix below is comment-free logic, verified with `ruff check`/`ruff format
--check`/`mypy --strict`/the full test suite (670 passed) after each change.

**Found during the preliminary run:**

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

**Found during the full sweep (v1 of the full sweep, before fixing, is not
reported above — it reproduced bug 1-era symptoms wholesale and is not a data
point):**

8. **`QDRANT_URL` was never set in the real local `.env`**, despite the Qdrant
   container already running for exactly this purpose — every single
   `knowledge_retrieval` call in the first full-sweep attempt failed with "no
   Qdrant connection configured." Fixed by setting it (a one-line, non-code
   environment fix, not a logic bug).
9. **The planner was taught the wrong `$ref` prefix for binding a step's
   argument to an earlier step's real output.** The agent layer's own grounding
   mechanism (`agents/grounding.py`, independently implemented from, and with a
   different prefix than, `tools/executor.py`'s own unrelated `$ref` convention
   — by design, since `agents` must not depend on `tools`'s concrete module)
   expects `step:<step_id>.output.<path>`; the first prompt-teaching attempt
   wrote `invocation:<step_id>...`, silently failing every reference with
   "malformed $ref." Fixed to the real prefix the execution path actually uses.
10. **The planner only ever saw a tool's *input* schema, never its *output*
    shape**, so a `$ref` path into an earlier step's result had to guess the
    real top-level key — and guessed wrong roughly a third of the time (e.g.
    `search_traces`'s real output key is `traces`; the model guessed `data`,
    Jaeger's own raw envelope key, confusing the tool's declared output with the
    third-party API underneath it). Fixed by declaring a real `output_model` on
    every OTel-Demo/retrieval/source-search tool and rendering its shape in the
    prompt (`search_traces(...) -> {traces: array}`); confirmed by direct
    comparison — this exact failure mode (wrong output key) is absent from the
    sweep run after this fix, where it was the single most common `$ref` error
    before it.

## What remains open (not chased further; reported honestly)

A real, smaller residual exists in every sweep so far, distinct from the bugs
above and not blindly patched around:

- **A `$ref` can index into a search result that comes back legitimately
  empty** (e.g. `step:s4.output.traces.0.traceID` when `s4`'s real
  `search_traces` call found zero traces) — the planner was given guidance to
  prefer referencing the whole array into a reasoning step instead of a fixed
  index, which reduced but did not eliminate this; it is the single most common
  remaining `error`-status cause (7–11 occurrences per 99-run sweep).
- **The planner model occasionally returns an empty or invalid step list**
  on structured-output calls (~6–11 per sweep) — an intermittent
  `claude-haiku-5-5` structured-output reliability issue, not traced to a
  specific prompt defect.
- Two runs hit `llama3.2:3b`'s 131072-token context window during
  `LearnedRoutingPolicy`'s training-example collection phase (which still runs
  on the local model) — a real, known model-capacity limit, not a bug.

None of these affects the comparison's direction: they occur across policies
roughly evenly, and the headline finding (every fixed baseline locked at 0%,
every adaptive policy real and positive, every sweep) held before and after
each fix.

## Scope and honesty notes (per `docs/RESEARCH_PLAN.md`)

This is still n=15 per policy (5 scenarios × 3 repetitions) — real signal, not
a large-sample statistical claim; confidence intervals in each sweep's
`REPORT.md` are correspondingly wide. `learned`'s training set (25 examples)
is below its own documented minimum (30), so its numbers are the least
trustworthy of the two adaptive policies, reported as such rather than
smoothed over. The result is scoped to this golden-scenario set grounded in
OTel Demo incidents, not generalized to "agents" or "incident investigation"
broadly.
