"""Pure functions computing the observable feature vector a `BudgetController`
decision is allowed to use (docs/RESEARCH_PLAN.md's feature list) — every feature
here is something actually knowable *before* the decision it informs, never a value
leaked back from this run's own eventual outcome. Deliberately does not read
`Verifier.verify`'s self-reported `confidence` — `RESEARCH_PLAN.md` warns against
treating that as a calibrated probability without validation, so it is read (and
only lightly weighted) inside `evaluation.policies.heuristic`'s `should_stop`
specifically, never folded into this general feature vector.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from agentforge.core.models import AgentState, PlanStep


@dataclass(frozen=True)
class StepFeatures:
    plan_length: int
    tool_dependency_count: int
    evidence_coverage: float
    prior_tool_failures: int
    remaining_tokens_fraction: float
    remaining_usd_fraction: float
    remaining_seconds_fraction: float
    remaining_steps_fraction: float
    retrieval_score_spread: float | None
    """`None` means no retrieval evidence exists yet — not the same as "zero
    spread" (perfectly confident retrieval); callers must treat the two cases
    differently rather than defaulting `None` to `0.0`.
    """


def compute_features(state: AgentState, step: PlanStep) -> StepFeatures:
    plan_length = len(state.plan.steps)
    tool_dependency_count = sum(1 for dep in state.plan.dependencies if dep.step_id == step.step_id)
    evidence_coverage = len(state.evidence) / plan_length if plan_length else 0.0
    prior_tool_failures = sum(1 for s in state.plan.steps if s.status == "failed")
    budget = state.budget
    return StepFeatures(
        plan_length=plan_length,
        tool_dependency_count=tool_dependency_count,
        evidence_coverage=evidence_coverage,
        prior_tool_failures=prior_tool_failures,
        remaining_tokens_fraction=_safe_fraction(budget.remaining_tokens, budget.total_tokens),
        remaining_usd_fraction=_safe_fraction(float(budget.remaining_usd), float(budget.total_usd)),
        remaining_seconds_fraction=_safe_fraction(budget.remaining_seconds, budget.total_seconds),
        remaining_steps_fraction=_safe_fraction(
            budget.max_steps - budget.spent_steps, budget.max_steps
        ),
        retrieval_score_spread=_retrieval_score_spread(state),
    )


def _safe_fraction(remaining: float, total: float) -> float:
    if total <= 0:
        return 0.0
    return max(0.0, min(1.0, remaining / total))


def _retrieval_score_spread(state: AgentState) -> float | None:
    """The spread (max - min) of dense/sparse scores across the most recent
    `knowledge_retrieval` tool call's results, when one has run — a cheap,
    non-model-confidence uncertainty proxy: a wide spread means retrieval found a
    clear top result, a narrow one means every candidate looked about as relevant,
    neither of which the model itself ever reports.
    """
    for evidence in reversed(state.evidence):
        if evidence.citation != "tool:knowledge_retrieval":
            continue
        try:
            payload = json.loads(evidence.content)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue
        results = payload.get("results", [])
        if not isinstance(results, list):
            continue
        scores = [
            score
            for result in results
            if isinstance(result, dict)
            for score in (result.get("dense_score"), result.get("sparse_score"))
            if isinstance(score, int | float)
        ]
        if not scores:
            continue
        return max(scores) - min(scores)
    return None
