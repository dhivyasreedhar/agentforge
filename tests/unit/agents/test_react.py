from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from agentforge.agents.checkpoint import InMemoryCheckpointStore
from agentforge.agents.runtime import AgentDependencies
from agentforge.agents.strategies.react import ReActStrategy
from agentforge.core.models import (
    AgentState,
    AgentTask,
    Budget,
    CompletionResponse,
    CostEstimate,
    ExecutionPlan,
    ModelToolCall,
    TokenUsage,
    ToolError,
    ToolResult,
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
        "strategy": "react",
        "budget": _budget(),
        "model_id": "fake-model",
        "created_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    return AgentTask(**defaults)  # type: ignore[arg-type]


def _state(task: AgentTask, **overrides: object) -> AgentState:
    defaults: dict[str, object] = {
        "task_id": task.task_id,
        "status": "running",
        "plan": ExecutionPlan(plan_id="p1", goal=task.goal),
        "budget": task.budget,
        "strategy": task.strategy,
        "model_id": task.model_id,
        "max_replan_rounds": task.max_replan_rounds,
        "created_at": task.created_at,
        "updated_at": task.created_at,
    }
    defaults.update(overrides)
    return AgentState(**defaults)  # type: ignore[arg-type]


def _deps(
    executor: FakeToolExecutor, tool_names: list[str], model: FakeModelProvider
) -> AgentDependencies:
    return AgentDependencies(
        model=model,
        tool_catalog=FakeToolCatalog([make_tool_definition(name) for name in tool_names]),
        tool_executor=executor,
        checkpoint_store=InMemoryCheckpointStore(),
    )


def _response(
    *, tool_calls: list[ModelToolCall] | None = None, text: str = ""
) -> CompletionResponse:
    return CompletionResponse(
        text=text,
        tool_calls=tool_calls or [],
        finish_reason="tool_calls" if tool_calls else "stop",
        usage=TokenUsage(prompt_tokens=10, completion_tokens=5),
        cost=CostEstimate(amount_usd=Decimal("0.001"), model_id="fake-model"),
        latency_seconds=0.01,
        model_id="fake-model",
        provider_name="fake",
    )


async def test_run_calls_a_tool_then_finishes_with_a_final_answer() -> None:
    task = _task()
    state = _state(task)
    model = FakeModelProvider(
        responses=[
            _response(tool_calls=[ModelToolCall(id="c1", name="t", arguments={})]),
            _response(text="final answer"),
        ]
    )
    deps = _deps(FakeToolExecutor(), ["t"], model)

    final_state = await ReActStrategy().run(task, state, deps)

    assert final_state.status == "done"
    assert final_state.plan.steps[0].status == "done"
    assert final_state.step_results[final_state.plan.steps[-1].step_id]["answer"] == "final answer"


async def test_write_action_requiring_approval_halts_then_resumes_after_approval() -> None:
    task = _task()
    state = _state(task)
    model = FakeModelProvider(
        responses=[
            _response(tool_calls=[ModelToolCall(id="c1", name="write_action", arguments={})]),
            _response(text="final answer"),
        ]
    )

    async def write_action(invocation: object) -> ToolResult:
        if invocation.pre_approved:  # type: ignore[attr-defined]
            return ToolResult(
                invocation_id=invocation.invocation_id,  # type: ignore[attr-defined]
                tool_name="write_action",
                ok=True,
                output={"wrote": True},
                latency_seconds=0.001,
            )
        return ToolResult(
            invocation_id=invocation.invocation_id,  # type: ignore[attr-defined]
            tool_name="write_action",
            ok=False,
            error=ToolError(code="approval_required", message="needs approval", retryable=False),
            latency_seconds=0.001,
        )

    executor = FakeToolExecutor({"write_action": write_action})
    deps = _deps(executor, ["write_action"], model)

    strategy = ReActStrategy()
    halted_state = await strategy.run(task, state, deps)
    assert halted_state.status == "awaiting_approval"
    assert halted_state.plan.steps[0].status == "awaiting_approval"

    final_state = await strategy.run(task, halted_state, deps)

    assert final_state.status == "done"
    assert final_state.plan.steps[0].status == "done"


async def test_reject_step_fails_the_pending_step_and_continues_the_loop() -> None:
    task = _task()
    state = _state(task)
    model = FakeModelProvider(
        responses=[
            _response(tool_calls=[ModelToolCall(id="c1", name="write_action", arguments={})]),
            _response(text="final answer despite the rejection"),
        ]
    )

    async def write_action(invocation: object) -> ToolResult:
        return ToolResult(
            invocation_id=invocation.invocation_id,  # type: ignore[attr-defined]
            tool_name="write_action",
            ok=False,
            error=ToolError(code="approval_required", message="needs approval", retryable=False),
            latency_seconds=0.001,
        )

    executor = FakeToolExecutor({"write_action": write_action})
    deps = _deps(executor, ["write_action"], model)

    strategy = ReActStrategy()
    halted_state = await strategy.run(task, state, deps)
    assert halted_state.status == "awaiting_approval"
    calls_before_reject = len(executor.calls)

    final_state = await strategy.reject_step(task, halted_state, deps)

    assert final_state.status == "done"
    assert final_state.plan.steps[0].status == "failed"
    assert len(executor.calls) == calls_before_reject  # reject never re-invokes the tool
    last_step_id = final_state.plan.steps[-1].step_id
    assert final_state.step_results[last_step_id]["answer"] == "final answer despite the rejection"


async def test_reject_step_is_a_no_op_when_nothing_is_pending() -> None:
    task = _task()
    state = _state(task)

    deps = _deps(FakeToolExecutor(), ["t"], FakeModelProvider())
    final_state = await ReActStrategy().reject_step(task, state, deps)

    assert final_state is state
