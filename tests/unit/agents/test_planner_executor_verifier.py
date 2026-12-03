from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from agentforge.agents.checkpoint import InMemoryCheckpointStore
from agentforge.agents.runtime import AgentDependencies
from agentforge.agents.strategies.planner_executor_verifier import PlannerExecutorVerifierStrategy
from agentforge.core.models import (
    AgentState,
    AgentTask,
    Budget,
    CompletionResponse,
    CostEstimate,
    ExecutionEvent,
    ExecutionPlan,
    PlanStep,
    StepBudget,
    TokenUsage,
)
from tests.fakes import FakeModelProvider
from tests.unit.agents._fakes import FakeToolCatalog, FakeToolExecutor, make_tool_definition


def _budget(**overrides: object) -> Budget:
    defaults: dict[str, object] = {
        "total_tokens": 100_000,
        "total_usd": Decimal("10.00"),
        "total_seconds": 600.0,
        "max_steps": 20,
    }
    defaults.update(overrides)
    return Budget(**defaults)  # type: ignore[arg-type]


def _task(**overrides: object) -> AgentTask:
    defaults: dict[str, object] = {
        "task_id": "t1",
        "goal": "investigate",
        "strategy": "planner_executor_verifier",
        "budget": _budget(),
        "model_id": "fake-model",
        "created_at": datetime.now(UTC),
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
        "max_replan_rounds": task.max_replan_rounds,
        "created_at": task.created_at,
        "updated_at": task.created_at,
    }
    defaults.update(overrides)
    return AgentState(**defaults)  # type: ignore[arg-type]


def _verification_response(*, sufficient: bool = True) -> CompletionResponse:
    return CompletionResponse(
        text="",
        structured_output={"sufficient": sufficient, "confidence": 0.9, "summary": "looks good"},
        finish_reason="stop",
        usage=TokenUsage(prompt_tokens=10, completion_tokens=5),
        cost=CostEstimate(amount_usd=Decimal("0.001"), model_id="fake-model"),
        latency_seconds=0.01,
        model_id="fake-model",
        provider_name="fake",
    )


class _FakeBudgetController:
    def __init__(self, *, should_verify_result: bool = True) -> None:
        self._should_verify_result = should_verify_result

    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> StepBudget:
        return StepBudget(
            model_tier=task.model_id,
            retrieval_k=5,
            use_rerank=False,
            use_multi_hop=False,
            max_tokens=256,
        )

    async def record_spend(
        self, task_id: str, step_id: str, usage: TokenUsage, cost_usd: float, seconds: float
    ) -> None:
        return None

    async def should_verify(self, task: AgentTask, state: AgentState) -> bool:
        return self._should_verify_result

    async def should_stop(self, task: AgentTask, state: AgentState) -> tuple[bool, str]:
        return False, ""


async def test_verification_runs_normally_when_budget_controller_allows_it() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[PlanStep(step_id="s1", description="check", kind="tool_call", tool_name="t")],
    )
    task = _task()
    state = _state(task, plan)
    model = FakeModelProvider(responses=[_verification_response(sufficient=True)])
    deps = AgentDependencies(
        model=model,
        tool_catalog=FakeToolCatalog([make_tool_definition("t")]),
        tool_executor=FakeToolExecutor(),
        checkpoint_store=InMemoryCheckpointStore(),
        budget_controller=_FakeBudgetController(should_verify_result=True),
    )

    final_state = await PlannerExecutorVerifierStrategy().run(task, state, deps)

    assert final_state.status == "done"
    assert model.complete_call_count == 1


async def test_should_verify_false_skips_the_verifier_call_entirely() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[PlanStep(step_id="s1", description="check", kind="tool_call", tool_name="t")],
    )
    task = _task()
    state = _state(task, plan)
    model = FakeModelProvider(responses=[_verification_response(sufficient=False)])
    events: list[ExecutionEvent] = []

    async def on_event(event: ExecutionEvent) -> None:
        events.append(event)

    deps = AgentDependencies(
        model=model,
        tool_catalog=FakeToolCatalog([make_tool_definition("t")]),
        tool_executor=FakeToolExecutor(),
        checkpoint_store=InMemoryCheckpointStore(),
        on_event=on_event,
        budget_controller=_FakeBudgetController(should_verify_result=False),
    )

    final_state = await PlannerExecutorVerifierStrategy().run(task, state, deps)

    assert final_state.status == "done"
    assert model.complete_call_count == 0
    skip_events = [e for e in events if e.event_type == "verification_completed"]
    assert len(skip_events) == 1
    assert skip_events[0].data == {"skipped": True}


async def test_reject_step_delegates_to_the_underlying_plan_and_execute_executor() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[
            PlanStep(
                step_id="s1",
                description="write",
                kind="tool_call",
                tool_name="write_action",
                status="awaiting_approval",
            )
        ],
    )
    task = _task()
    state = _state(task, plan, status="awaiting_approval")
    deps = AgentDependencies(
        model=FakeModelProvider(),
        tool_catalog=FakeToolCatalog([make_tool_definition("write_action")]),
        tool_executor=FakeToolExecutor(),
        checkpoint_store=InMemoryCheckpointStore(),
    )

    final_state = await PlannerExecutorVerifierStrategy().reject_step(task, state, deps)

    assert final_state.status == "failed"
    assert final_state.plan.steps[0].status == "failed"
