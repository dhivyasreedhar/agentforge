"""Policy family 2 — the rule-based adaptive execution policy. Thresholds are rules
of thumb over `evaluation.features.compute_features`'s vector, fitted by hand against
the dev-split scenarios (`scenarios.dev_test_split`), not learned — that's
`evaluation.policies.learned`'s job.

Deliberately does NOT read `Verifier.verify`'s self-reported `confidence` anywhere in
`should_stop`: `should_stop` is called by `plan_and_execute._execute_dag` after every
plan level, mid-DAG-execution — before `planner_executor_verifier` ever runs a
verification pass over the finished run. By the time any `confidence` value exists,
`should_stop` has already finished deciding for that run. `should_stop` here is
budget-pressure + evidence-coverage only, and both are reported honestly in
`docs/RESEARCH_RESULTS.md` as structural signals, not a calibrated probability
dressed up as one — consistent with `docs/RESEARCH_PLAN.md`'s explicit warning
against trusting self-reported model confidence without validation.
"""

from __future__ import annotations

from agentforge.core.models import AgentState, AgentTask, PlanStep, StepBudget, TokenUsage
from agentforge.evaluation.features import compute_features
from agentforge.models.capability_registry import ModelCapabilityRegistry

# A retrieval score spread narrower than this is read as "every candidate looked
# about as relevant" — ambiguous enough to justify a deeper, more expensive search.
_WEAK_RETRIEVAL_SPREAD = 0.1
_VERY_WEAK_RETRIEVAL_SPREAD = 0.03

_EVIDENCE_COVERAGE_SUFFICIENT = 0.9
_EVIDENCE_COVERAGE_HIGH_FOR_VERIFY_SKIP = 0.8
_TIGHT_BUDGET_FRACTION = 0.25


def _fraction(remaining: float, total: float) -> float:
    if total <= 0:
        return 0.0
    return max(0.0, min(1.0, remaining / total))


class HeuristicAdaptivePolicy:
    """Four independent ablation flags (default `True`), one per decision this
    policy can make adaptively — flipping one to `False` forces that specific
    decision back to a fixed, non-adaptive default without touching the other
    three. This is deliberately one class with four flags rather than four
    near-duplicate policy classes, since the four ablations this research design
    needs are exactly these four flags turned off one at a time.
    """

    def __init__(
        self,
        registry: ModelCapabilityRegistry,
        *,
        adaptive_model_routing: bool = True,
        adaptive_retrieval: bool = True,
        adaptive_verification: bool = True,
        early_stopping: bool = True,
    ) -> None:
        self._registry = registry
        self._adaptive_model_routing = adaptive_model_routing
        self._adaptive_retrieval = adaptive_retrieval
        self._adaptive_verification = adaptive_verification
        self._early_stopping = early_stopping

    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> StepBudget:
        features = compute_features(state, step)

        if not self._adaptive_model_routing:
            tier = "mid"
        elif features.prior_tool_failures >= 2:
            tier = "capable"
        elif features.prior_tool_failures >= 1 or (
            features.retrieval_score_spread is not None
            and features.retrieval_score_spread < _VERY_WEAK_RETRIEVAL_SPREAD
        ):
            tier = "mid"
        else:
            tier = "cheap"

        if not self._adaptive_retrieval:
            retrieval_k, use_rerank, use_multi_hop = 5, False, False
        elif features.retrieval_score_spread is None:
            retrieval_k, use_rerank, use_multi_hop = 3, False, False
        elif features.retrieval_score_spread < _VERY_WEAK_RETRIEVAL_SPREAD:
            retrieval_k, use_rerank, use_multi_hop = 10, True, True
        elif features.retrieval_score_spread < _WEAK_RETRIEVAL_SPREAD:
            retrieval_k, use_rerank, use_multi_hop = 8, True, False
        else:
            retrieval_k, use_rerank, use_multi_hop = 3, False, False

        max_tokens = {"cheap": 512, "mid": 1024, "capable": 2048}[tier]
        return StepBudget(
            model_tier=self._registry.tier_model_id(tier),
            retrieval_k=retrieval_k,
            use_rerank=use_rerank,
            use_multi_hop=use_multi_hop,
            max_tokens=max_tokens,
        )

    async def record_spend(
        self,
        task_id: str,
        step_id: str,
        usage: TokenUsage,
        cost_usd: float,
        seconds: float,
    ) -> None:
        return None

    async def should_verify(self, task: AgentTask, state: AgentState) -> bool:
        if not self._adaptive_verification:
            return True
        plan_length = len(state.plan.steps)
        evidence_coverage = len(state.evidence) / plan_length if plan_length else 0.0
        prior_tool_failures = sum(1 for s in state.plan.steps if s.status == "failed")
        evidence_is_already_sufficient = (
            evidence_coverage >= _EVIDENCE_COVERAGE_HIGH_FOR_VERIFY_SKIP
            and prior_tool_failures == 0
        )
        return not evidence_is_already_sufficient

    async def should_stop(self, task: AgentTask, state: AgentState) -> tuple[bool, str]:
        if not self._early_stopping:
            return False, ""
        budget = state.budget
        budget_pressure = min(
            _fraction(float(budget.remaining_usd), float(budget.total_usd)),
            _fraction(budget.remaining_seconds, budget.total_seconds),
            _fraction(budget.max_steps - budget.spent_steps, budget.max_steps),
        )
        plan_length = len(state.plan.steps)
        evidence_coverage = len(state.evidence) / plan_length if plan_length else 0.0
        if (
            evidence_coverage >= _EVIDENCE_COVERAGE_SUFFICIENT
            and budget_pressure <= _TIGHT_BUDGET_FRACTION
        ):
            return True, (
                f"evidence coverage {evidence_coverage:.0%} already sufficient and only "
                f"{budget_pressure:.0%} of the tightest remaining budget dimension is left"
            )
        return False, ""
