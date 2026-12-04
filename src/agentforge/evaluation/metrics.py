"""Concrete `EvaluationMetric` implementations (`core.protocols.EvaluationMetric`) —
the evaluation harness's real scoring of an investigation run against a
`GoldenScenario`'s ground truth. Every metric is deterministic — never LLM-judged,
the same rule `models/comparison.py` already follows for model-comparison scoring.
"""

from __future__ import annotations

from agentforge.core.models import (
    AgentState,
    GoldenScenario,
    IncidentReport,
    MetricResult,
    PlanStep,
    ScoringContext,
)
from agentforge.core.protocols import EvaluationMetric

_GENERATE_INCIDENT_REPORT_TOOL = "generate_incident_report"


def extract_incident_report(state: AgentState) -> IncidentReport | None:
    """Finds the `generate_incident_report` tool-call step's output in a completed
    `AgentState` and validates it as an `IncidentReport` — the plan always ends with
    a separate synthesizing `model_call` step (see `agents.planner`'s system
    prompt), so the structured report itself is not `ExecutionResult.summary`; it
    only lives in `AgentState.step_results`, which `ExecutionResult` doesn't carry.
    Returns `None` when no such step ran (or ran but didn't succeed) — not every
    task is an incident investigation, and a failed/budget-exhausted run may never
    have reached that step.
    """

    report_step = _report_step(state.plan.steps)
    if report_step is None or report_step.status != "done":
        return None
    output = state.step_results.get(report_step.step_id)
    if output is None:
        return None
    return IncidentReport.model_validate(output)


def _report_step(steps: list[PlanStep]) -> PlanStep | None:
    for step in steps:
        if step.tool_name == _GENERATE_INCIDENT_REPORT_TOOL:
            return step
    return None


class AffectedServiceMatch:
    """Does the scenario's `expected_service` appear (case-insensitive) among the
    report's `affected_services`?
    """

    def score(self, context: ScoringContext, ground_truth: GoldenScenario) -> MetricResult:
        if context.report is None:
            return MetricResult(metric_name="affected_service_match", value=0.0, passed=False)
        expected = ground_truth.expected_service.lower()
        matched = any(expected in service.lower() for service in context.report.affected_services)
        return MetricResult(
            metric_name="affected_service_match", value=1.0 if matched else 0.0, passed=matched
        )


class RootCauseKeywordMatch:
    """The fraction of `GoldenScenario.root_cause_keywords` that appear
    (case-insensitive substring) somewhere in the report's `observations` or
    `recommended_remediation`. Graded 0.0-1.0 — a partial match is real, honestly-
    reported partial credit, not rounded up or down.
    """

    def score(self, context: ScoringContext, ground_truth: GoldenScenario) -> MetricResult:
        if context.report is None or not ground_truth.root_cause_keywords:
            return MetricResult(metric_name="root_cause_keyword_match", value=0.0, passed=False)
        haystack = " ".join(
            [*context.report.observations, context.report.recommended_remediation]
        ).lower()
        hits = sum(1 for keyword in ground_truth.root_cause_keywords if keyword.lower() in haystack)
        fraction = hits / len(ground_truth.root_cause_keywords)
        return MetricResult(
            metric_name="root_cause_keyword_match", value=fraction, passed=fraction >= 0.5
        )


class Cost:
    """Total real `CostEstimate.amount_usd` spent on the run, read from
    `ExecutionResult.budget_spent` — never estimated.
    """

    def score(self, context: ScoringContext, _ground_truth: GoldenScenario) -> MetricResult:
        return MetricResult(
            metric_name="cost_usd", value=float(context.result.budget_spent.spent_usd)
        )


class Latency:
    """Wall-clock seconds from the first to the last `ExecutionEvent`, per
    `RESEARCH_PLAN.md`'s instruction to read latency from `run_events` rather than
    estimate it.
    """

    def score(self, context: ScoringContext, _ground_truth: GoldenScenario) -> MetricResult:
        if len(context.events) < 2:
            return MetricResult(metric_name="latency_seconds", value=0.0)
        ordered = sorted(context.events, key=lambda e: e.occurred_at)
        elapsed = (ordered[-1].occurred_at - ordered[0].occurred_at).total_seconds()
        return MetricResult(metric_name="latency_seconds", value=elapsed)


ALL_METRICS: list[EvaluationMetric] = [
    AffectedServiceMatch(),
    RootCauseKeywordMatch(),
    Cost(),
    Latency(),
]


def score_run(context: ScoringContext, scenario: GoldenScenario) -> list[MetricResult]:
    return [metric.score(context, scenario) for metric in ALL_METRICS]
