# Research Plan: Adaptive Budget-Aware Agent Execution

Status: adaptive budget-aware execution's implementation is done (see
`docs/ROADMAP.md`); this document fixed the experimental design *before* that
implementation existed, specifically so the real empirical comparison, once run,
executes a plan laid down in advance rather than retrofitting a story onto whatever
numbers come out. No number in this document is a result — every number-shaped thing
here is a placeholder for "to be measured," explicitly marked as such. The full
planned sweep (all 5 policies × 3 repetitions × the 4 ablations, `scripts/
run_research_experiments.py --execute`) has since run — three full times, in fact,
the first two surfacing real engine bugs along the way — see
`docs/RESEARCH_RESULTS.md` for the real numbers, the reproducibility across sweeps,
and the honesty-commitment caveats (n=15/policy, `learned`'s below-minimum training
set) that still apply in full.

## Problem statement

Running an autonomous investigation agent against a fixed, uniform budget per step
(always the expensive model, always deep retrieval, regardless of how hard or easy a given
step actually is) is the default and the simplest thing to build — it's exactly what
the engine does with no budget controller configured. It is very likely wasteful: trivial steps (e.g. "read this one config file")
don't need the expensive model or deep retrieval; hard steps (e.g. correlating a trace
anomaly with a metric regression across services) might need more than a uniform budget
gives them. **Adaptive budget-aware execution** is the hypothesis that allocating budget
per-step based on estimated step difficulty/value, and reallocating as the investigation
progresses, improves the accuracy-cost-latency tradeoff versus fixed allocation.

## Hypothesis

H1: For incident-investigation tasks of the kind in the evaluation harness's
golden-scenario set, an adaptive budget controller achieves higher accuracy-per-dollar
and/or accuracy-per-second than any single fixed-budget baseline, at equal or lower
total budget.

This is stated as a hypothesis to be tested, not a claim. The real empirical
comparison may falsify it; a falsified H1 is a reportable, valid result, not a failed
experiment.

## Independent variables

- **Budget policy**: fixed-cheap / fixed-expensive / fixed-even-split (baselines, defined
  below) vs. adaptive (the `BudgetController` implementation under test).
- **Model tier routing**: which model (from the model inference gateway) a step uses, as decided by
  the active budget policy.
- **Retrieval depth**: `k` (number of chunks) and whether reranking/multi-hop is used for
  a given retrieval step, as decided by the active budget policy.
- **Total budget**: held constant across conditions within one comparison (same total
  tokens/$/time ceiling), so differences are attributable to allocation strategy, not to
  one condition simply getting more budget.

## Dependent variables (what gets measured)

- **Accuracy**: does the run's final report identify the ground-truth root cause recorded
  in the golden scenario? Scored by the evaluation harness's `EvaluationMetric`
  implementations — the exact scoring rubric (exact match on affected service + causal
  factor, or a graded rubric) is decided when the evaluation harness is actually
  planned, not asserted here.
- **Cost**: total `CostEstimate.amount_usd` summed from the Model Gateway's real per-call
  responses (`ARCHITECTURE.md` Section 2) — never estimated or modeled, always the sum of
  actually-recorded spend for that run.
- **Latency**: wall-clock time from run creation to `done`/`budget_exhausted`/`failed`,
  read from `run_events` timestamps.

## Baselines

1. **Fixed-cheap**: every step always uses the cheapest available model tier and the
   shallowest retrieval depth, regardless of step content.
2. **Fixed-expensive**: every step always uses the most capable available model tier and
   the deepest retrieval depth.
3. **Fixed-even-split**: the total run budget is divided evenly across the plan's nodes
   at plan time (no reallocation as the run progresses), with model tier/retrieval depth
   chosen to fit each node's even share.

The adaptive controller is compared against all three, not just the most favorable one.

## Evaluation set

Golden scenarios are manufactured via the OTel Demo's feature-flag fault-injection tool
(`ARCHITECTURE.md` Section 8, eval-mode-only), using the demo's built-in fault flags (the
exact set of flags the demo ships, and which of them we use, is confirmed against the
demo's actual feature-flag service when the OTel Demo reference application stands it
up — not enumerated here from memory, to avoid asserting specifics about the demo that
haven't been verified; see `DATA_SOURCES.md`). Each golden scenario records: the
injected fault, the expected root cause, and the expected affected service(s), as
ground truth for scoring. The evaluation set's size and composition (how many
scenarios, how many repetitions per scenario to control for model-call variance) is
decided when the evaluation harness is actually planned, when we know what's actually
practical to run repeatedly against real models without unbounded cost — not fixed
here as an arbitrary number.

**Decided once the evaluation harness and adaptive budget-aware execution were
actually planned** (this section updated once the decision was actually made, per
this document's own rule): the evaluation set is exactly the 5 golden scenarios the
OTel Demo reference application built (one per `FaultCategory`: `latency`, `failed_requests`,
`resource_pressure`, `configuration_error`, `dependency_failure`) — "IncidentBench" in this
project's own usage names this set, not a separate, larger benchmark. This is a genuinely
small N; confidence intervals computed over it will be wide, and that is reported as a
limitation, not smoothed over. `scenarios.dev_test_split` fixes a 3/2 dev/held-out-test
split with no `FaultCategory` appearing in both: dev = `cartFailure` (failed_requests),
`adHighCpu` (resource_pressure), `paymentUnreachable` (dependency_failure); held-out test =
`imageSlowLoad` (latency), `productCatalogFailure` (configuration_error).
`HeuristicAdaptivePolicy`'s thresholds and `LearnedRoutingPolicy`'s training only ever see
dev-split traces; comparison numbers reported in `docs/RESEARCH_RESULTS.md` are computed on
the held-out test split, per the honesty commitments below.

## Honesty commitments

These are binding on how adaptive budget-aware execution (and the evaluation harness
in general) gets reported:

1. **No benchmark numbers are stated before the run that produced them.** The only
   numbers in this repository are either explicitly marked preliminary (a small,
   limited-scope real run — see `docs/RESEARCH_RESULTS.md`) or traced to the full
   planned sweep once it runs; nothing is typed in ahead of a real run.
2. **Every reported number traces to a logged run.** A number in a results writeup must be
   reconstructable from `run_events`/evaluation records in Postgres — never typed in from
   memory or estimation.
3. **Negative and null results are reported as such.** If H1 is falsified, or the
   adaptive controller performs worse than a baseline on some or all metrics, that is
   reported plainly, not reframed.
4. **Variance is reported, not hidden.** Given LLM call non-determinism, single-run
   comparisons are not treated as conclusive; repetitions and their spread are reported
   alongside any mean/aggregate.
5. **Scope of claims matches scope of evidence.** A result on this golden-scenario
   set (grounded in OTel Demo incidents) is reported as exactly that — not generalized to
   "agents" or "incident investigation" broadly.
