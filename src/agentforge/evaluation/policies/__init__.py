"""Real `core.protocols.BudgetController` implementations — adaptive budget-aware
execution's research contribution. `fixed` holds the three static baselines (policy
family 1 is `FixedExpensivePolicy`, the static frontier-model execution baseline),
`heuristic` the rule-based adaptive policy (family 2), `learned` the calibrated
routing policy trained on development traces (family 3, if enough data exists).
"""

from __future__ import annotations

from agentforge.core.protocols import BudgetController
from agentforge.evaluation.policies.fixed import (
    FixedCheapPolicy,
    FixedEvenSplitPolicy,
    FixedExpensivePolicy,
)
from agentforge.evaluation.policies.heuristic import HeuristicAdaptivePolicy
from agentforge.evaluation.policies.learned import LearnedRoutingPolicy
from agentforge.models.capability_registry import ModelCapabilityRegistry

BUDGET_POLICY_NAMES: tuple[str, ...] = (
    "none",
    "fixed-cheap",
    "fixed-expensive",
    "fixed-even",
    "heuristic",
    "learned",
)


def build_budget_controller(
    policy_name: str, registry: ModelCapabilityRegistry
) -> BudgetController | None:
    """Maps a `--budget-policy`/`budget_policy` request-body name (one of
    `BUDGET_POLICY_NAMES`) to a real policy instance — shared by `cli.py` and the
    `/v1/agent-tasks` API route so the mapping exists in exactly one place.
    `"none"` (the default both callers use) returns `None`, reproducing every
    strategy's fixed-budget behavior unchanged.
    """

    if policy_name == "none":
        return None
    if policy_name == "fixed-cheap":
        return FixedCheapPolicy(registry)
    if policy_name == "fixed-expensive":
        return FixedExpensivePolicy(registry)
    if policy_name == "fixed-even":
        return FixedEvenSplitPolicy(registry)
    if policy_name == "heuristic":
        return HeuristicAdaptivePolicy(registry)
    if policy_name == "learned":
        # With no dev-trace training data available outside the research-experiment
        # runner, this honestly degrades to the heuristic's own decisions (see
        # LearnedRoutingPolicy.sufficient_data) rather than fabricating training
        # data — scripts/run_research_experiments.py is what actually trains this
        # policy on real dev-split traces.
        return LearnedRoutingPolicy(registry, training_examples=[])
    raise ValueError(f"unknown budget policy {policy_name!r}")
