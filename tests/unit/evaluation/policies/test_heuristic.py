from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from agentforge.core.models import (
    AgentState,
    AgentTask,
    Budget,
    EvidenceReference,
    ExecutionPlan,
    PlanStep,
)
from agentforge.evaluation.policies.heuristic import HeuristicAdaptivePolicy
from tests.unit.evaluation.policies._registry import fake_registry

_NOW = datetime.now(UTC)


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


def _state(task: AgentTask, plan: ExecutionPlan, **overrides: object) -> AgentState:
    defaults: dict[str, object] = {
        "task_id": task.task_id,
        "status": "running",
        "plan": plan,
        "budget": task.budget,
        "strategy": task.strategy,
        "model_id": task.model_id,
        "created_at": task.created_at,
        "updated_at": task.created_at,
    }
    defaults.update(overrides)
    return AgentState(**defaults)  # type: ignore[arg-type]


def _step(step_id: str, *, status: str = "pending") -> PlanStep:
    return PlanStep(
        step_id=step_id, description=step_id, kind="tool_call", tool_name="t", status=status
    )  # type: ignore[arg-type]


def _tool_evidence(step_id: str) -> EvidenceReference:
    return EvidenceReference(
        evidence_id=f"e-{step_id}",
        source_step_id=step_id,
        source_kind="tool_result",
        content="{}",
        citation="tool:t",
    )


def _retrieval_evidence(spread: float) -> EvidenceReference:
    payload = json.dumps({"results": [{"dense_score": 0.0}, {"dense_score": spread}]})
    return EvidenceReference(
        evidence_id="e1",
        source_step_id="s0",
        source_kind="tool_result",
        content=payload,
        citation="tool:knowledge_retrieval",
    )


async def test_default_allocation_is_cheap_with_shallow_retrieval() -> None:
    policy = HeuristicAdaptivePolicy(fake_registry())
    step = _step("s1")
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task()
    state = _state(task, plan)

    budget = await policy.allocate(task, state, step)

    assert budget.model_tier == "fake-cheap"
    assert budget.retrieval_k == 3
    assert budget.use_rerank is False


async def test_prior_tool_failures_escalate_model_tier() -> None:
    policy = HeuristicAdaptivePolicy(fake_registry())
    failed = _step("a", status="failed")
    step = _step("b")
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[failed, step])
    task = _task()
    state = _state(task, plan)

    budget = await policy.allocate(task, state, step)

    assert budget.model_tier == "fake-mid"


async def test_weak_retrieval_spread_enables_rerank_and_deeper_retrieval() -> None:
    policy = HeuristicAdaptivePolicy(fake_registry())
    step = _step("s1")
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task()
    state = _state(task, plan, evidence=[_retrieval_evidence(0.02)])

    budget = await policy.allocate(task, state, step)

    assert budget.use_rerank is True
    assert budget.use_multi_hop is True
    assert budget.retrieval_k == 10


async def test_adaptive_model_routing_ablation_forces_mid_tier() -> None:
    policy = HeuristicAdaptivePolicy(fake_registry(), adaptive_model_routing=False)
    failed = _step("a", status="failed")
    step = _step("b")
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[failed, step])
    task = _task()
    state = _state(task, plan)

    budget = await policy.allocate(task, state, step)

    assert budget.model_tier == "fake-mid"


async def test_adaptive_retrieval_ablation_forces_fixed_depth() -> None:
    policy = HeuristicAdaptivePolicy(fake_registry(), adaptive_retrieval=False)
    step = _step("s1")
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task()
    state = _state(task, plan, evidence=[_retrieval_evidence(0.02)])

    budget = await policy.allocate(task, state, step)

    assert budget.retrieval_k == 5
    assert budget.use_rerank is False
    assert budget.use_multi_hop is False


async def test_adaptive_verification_ablation_never_skips_verification() -> None:
    policy = HeuristicAdaptivePolicy(fake_registry(), adaptive_verification=False)
    step = _step("s1", status="done")
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task()
    state = _state(task, plan, evidence=[_tool_evidence("s1")])

    assert await policy.should_verify(task, state) is True


async def test_adaptive_verification_skips_when_coverage_is_high_and_no_failures() -> None:
    policy = HeuristicAdaptivePolicy(fake_registry())
    step = _step("s1", status="done")
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task()
    state = _state(task, plan, evidence=[_tool_evidence("s1")])

    assert await policy.should_verify(task, state) is False


async def test_early_stopping_ablation_never_stops() -> None:
    policy = HeuristicAdaptivePolicy(fake_registry(), early_stopping=False)
    step = _step("s1", status="done")
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task(budget=_budget(max_steps=1))
    tight_budget = task.budget.model_copy(update={"spent_steps": 1})
    state = _state(task, plan, evidence=[_tool_evidence("s1")], budget=tight_budget)

    stop, _ = await policy.should_stop(task, state)
    assert stop is False


async def test_should_stop_fires_when_coverage_high_and_budget_tight() -> None:
    policy = HeuristicAdaptivePolicy(fake_registry())
    step = _step("s1", status="done")
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    task = _task(budget=_budget(max_steps=1))
    tight_budget = task.budget.model_copy(update={"spent_steps": 1})
    state = _state(task, plan, evidence=[_tool_evidence("s1")], budget=tight_budget)

    stop, reason = await policy.should_stop(task, state)
    assert stop is True
    assert reason
