from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from agentforge.core.models import (
    AgentState,
    AgentTask,
    Budget,
    ExecutionPlan,
    PlanStep,
    TokenUsage,
)
from agentforge.evaluation.policies.fixed import (
    FixedCheapPolicy,
    FixedEvenSplitPolicy,
    FixedExpensivePolicy,
)
from tests.unit.evaluation.policies._registry import fake_registry

_NOW = datetime.now(UTC)
_STEP = PlanStep(step_id="s1", description="check", kind="tool_call", tool_name="t")
_PLAN = ExecutionPlan(plan_id="p1", goal="investigate", steps=[_STEP])


def _budget(**overrides: object) -> Budget:
    defaults: dict[str, object] = {
        "total_tokens": 10_000,
        "total_usd": Decimal("1.00"),
        "total_seconds": 100.0,
        "max_steps": 5,
    }
    defaults.update(overrides)
    return Budget(**defaults)  # type: ignore[arg-type]


def _task(**overrides: object) -> AgentTask:
    defaults: dict[str, object] = {
        "task_id": "t1",
        "goal": "investigate",
        "strategy": "plan_and_execute",
        "budget": _budget(),
        "model_id": "fake-model",
        "created_at": _NOW,
    }
    defaults.update(overrides)
    return AgentTask(**defaults)  # type: ignore[arg-type]


def _state(task: AgentTask) -> AgentState:
    return AgentState(
        task_id=task.task_id,
        status="running",
        plan=_PLAN,
        budget=task.budget,
        strategy=task.strategy,
        model_id=task.model_id,
        created_at=task.created_at,
        updated_at=task.created_at,
    )


async def test_fixed_cheap_policy_always_allocates_cheap_tier_and_shallow_retrieval() -> None:
    policy = FixedCheapPolicy(fake_registry())
    task = _task()
    budget = await policy.allocate(task, _state(task), _STEP)

    assert budget.model_tier == "fake-cheap"
    assert budget.use_rerank is False
    assert budget.use_multi_hop is False
    assert await policy.should_verify(task, _state(task)) is True
    assert await policy.should_stop(task, _state(task)) == (False, "")


async def test_fixed_expensive_policy_always_allocates_capable_tier_and_deep_retrieval() -> None:
    policy = FixedExpensivePolicy(fake_registry())
    task = _task()
    budget = await policy.allocate(task, _state(task), _STEP)

    assert budget.model_tier == "fake-capable"
    assert budget.retrieval_k == 10
    assert budget.use_rerank is True
    assert budget.use_multi_hop is True


async def test_fixed_even_split_policy_picks_tier_by_even_share_size() -> None:
    policy = FixedEvenSplitPolicy(fake_registry())
    small_task = _task(budget=_budget(total_tokens=1000, max_steps=10))
    large_task = _task(budget=_budget(total_tokens=40_000, max_steps=10))

    small_budget = await policy.allocate(small_task, _state(small_task), _STEP)
    large_budget = await policy.allocate(large_task, _state(large_task), _STEP)

    assert small_budget.model_tier == "fake-cheap"
    assert large_budget.model_tier == "fake-capable"


async def test_fixed_policies_never_record_spend_errors_and_never_stop_early() -> None:
    for policy in (
        FixedCheapPolicy(fake_registry()),
        FixedExpensivePolicy(fake_registry()),
        FixedEvenSplitPolicy(fake_registry()),
    ):
        task = _task()
        usage = TokenUsage(prompt_tokens=0, completion_tokens=0)
        await policy.record_spend("t1", "s1", usage=usage, cost_usd=0.0, seconds=0.0)
        stop, reason = await policy.should_stop(task, _state(task))
        assert stop is False
        assert reason == ""
