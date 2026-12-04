"""Fixed-policy budget enforcement — the simple mechanism every execution strategy
actually uses: track spend across all four dimensions (steps, tokens, dollars,
seconds) and say which one, if any, is exhausted. The *adaptive* allocation decision
(which model tier, how much budget per step, given estimated step value) is the
adaptive budget-aware execution research contribution, implemented as real
`BudgetController`s in `evaluation.policies`; this module is deliberately not that.
"""

from __future__ import annotations

from decimal import Decimal

from agentforge.core.models import Budget, TokenUsage

BudgetDimension = str


def record_step_spend(
    budget: Budget,
    *,
    usage: TokenUsage | None = None,
    cost_usd: Decimal = Decimal(0),
    seconds: float = 0.0,
) -> Budget:
    """`Budget` is treated as immutable, like every other core value object — this
    returns a new instance with one more step spent and the given usage/cost/time
    added, rather than mutating in place.
    """

    return budget.model_copy(
        update={
            "spent_steps": budget.spent_steps + 1,
            "spent_tokens": budget.spent_tokens + (usage.total_tokens if usage is not None else 0),
            "spent_usd": budget.spent_usd + cost_usd,
            "spent_seconds": budget.spent_seconds + seconds,
        }
    )


def exhausted_dimension(budget: Budget) -> BudgetDimension | None:
    """The name of the first exhausted dimension, checked in a fixed, documented
    order, or `None` if the budget still has room in every dimension.
    """

    if budget.spent_steps >= budget.max_steps:
        return "max_steps"
    if budget.spent_tokens >= budget.total_tokens:
        return "total_tokens"
    if budget.spent_usd >= budget.total_usd:
        return "total_usd"
    if budget.spent_seconds >= budget.total_seconds:
        return "total_seconds"
    return None
