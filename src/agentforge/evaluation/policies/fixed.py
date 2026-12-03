"""Static baselines. None of the three ever adapts mid-run: `should_verify` always
returns `True`, `should_stop` always returns `(False, "")` — a fixed policy's defining
property, not an oversight.
"""

from __future__ import annotations

from agentforge.core.models import AgentState, AgentTask, PlanStep, StepBudget, TokenUsage
from agentforge.models.capability_registry import ModelCapabilityRegistry


class _FixedPolicy:
    """Shared machinery for the three fixed-configuration policies — only the
    per-step `StepBudget` `allocate` returns differs between them.
    """

    def __init__(self, registry: ModelCapabilityRegistry) -> None:
        self._registry = registry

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
        return True

    async def should_stop(self, task: AgentTask, state: AgentState) -> tuple[bool, str]:
        return False, ""


class FixedCheapPolicy(_FixedPolicy):
    """Always the cheapest tier, shallowest retrieval, no rerank/multi-hop."""

    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> StepBudget:
        return StepBudget(
            model_tier=self._registry.tier_model_id("cheap"),
            retrieval_k=3,
            use_rerank=False,
            use_multi_hop=False,
            max_tokens=512,
        )


class FixedExpensivePolicy(_FixedPolicy):
    """Policy family 1 — the static frontier-model execution baseline: always the
    most capable tier, deepest retrieval, rerank + multi-hop always on.
    """

    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> StepBudget:
        return StepBudget(
            model_tier=self._registry.tier_model_id("capable"),
            retrieval_k=10,
            use_rerank=True,
            use_multi_hop=True,
            max_tokens=2048,
        )


class FixedEvenSplitPolicy(_FixedPolicy):
    """Divides the task's declared step budget evenly across every step's token
    allowance, and picks a tier by how large that even share actually is — a single
    consistent proxy for "how much can each step actually afford," never a tier
    chosen on some other basis. Uses `task.budget.max_steps` (the task's declared
    step ceiling, known upfront) as the divisor — `allocate` only ever receives the
    original `task` plus the live `state`, never the eventual real step count a
    still-being-planned run will use.
    """

    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> StepBudget:
        steps = max(1, task.budget.max_steps)
        even_share_tokens = max(1, task.budget.total_tokens // steps)
        if even_share_tokens >= 2048:
            tier = "capable"
        elif even_share_tokens >= 512:
            tier = "mid"
        else:
            tier = "cheap"
        return StepBudget(
            model_tier=self._registry.tier_model_id(tier),
            retrieval_k=5,
            use_rerank=False,
            use_multi_hop=False,
            max_tokens=even_share_tokens,
        )
