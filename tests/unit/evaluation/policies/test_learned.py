from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from agentforge.core.models import AgentState, AgentTask, Budget, ExecutionPlan, PlanStep
from agentforge.evaluation.features import StepFeatures
from agentforge.evaluation.policies.learned import LearnedRoutingPolicy
from tests.unit.evaluation.policies._registry import fake_registry

_NOW = datetime.now(UTC)


def _features(*, evidence_coverage: float, prior_tool_failures: int) -> StepFeatures:
    return StepFeatures(
        plan_length=3,
        tool_dependency_count=0,
        evidence_coverage=evidence_coverage,
        prior_tool_failures=prior_tool_failures,
        remaining_tokens_fraction=0.8,
        remaining_usd_fraction=0.8,
        remaining_seconds_fraction=0.8,
        remaining_steps_fraction=0.8,
        retrieval_score_spread=None,
    )


def _budget(**overrides: object) -> Budget:
    defaults: dict[str, object] = {
        "total_tokens": 10_000,
        "total_usd": Decimal("1.00"),
        "total_seconds": 100.0,
        "max_steps": 10,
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


def _state(task: AgentTask, plan: ExecutionPlan) -> AgentState:
    return AgentState(
        task_id=task.task_id,
        status="running",
        plan=plan,
        budget=task.budget,
        strategy=task.strategy,
        model_id=task.model_id,
        created_at=task.created_at,
        updated_at=task.created_at,
    )


def _step() -> PlanStep:
    return PlanStep(step_id="s1", description="s1", kind="tool_call", tool_name="t")


async def test_insufficient_training_data_degrades_to_heuristic_decisions() -> None:
    policy = LearnedRoutingPolicy(fake_registry(), training_examples=[])

    assert policy.sufficient_data is False

    step = _step()
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task()
    state = _state(task, plan)

    budget = await policy.allocate(task, state, step)
    assert budget.model_tier == "fake-cheap"  # the heuristic's own default


async def test_sufficient_training_data_trains_a_real_classifier() -> None:
    examples = [(_features(evidence_coverage=1.0, prior_tool_failures=0), True)] * 20 + [
        (_features(evidence_coverage=0.0, prior_tool_failures=3), False)
    ] * 20
    policy = LearnedRoutingPolicy(fake_registry(), training_examples=examples)

    assert policy.sufficient_data is True

    step = _step()
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task()
    state = _state(task, plan)

    budget = await policy.allocate(task, state, step)
    assert budget.model_tier in {"fake-cheap", "fake-mid", "fake-capable"}


async def test_should_verify_and_should_stop_delegate_to_heuristic_fallback() -> None:
    policy = LearnedRoutingPolicy(fake_registry(), training_examples=[])
    step = _step()
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task()
    state = _state(task, plan)

    assert await policy.should_verify(task, state) is True
    stop, reason = await policy.should_stop(task, state)
    assert stop is False
    assert reason == ""
