from __future__ import annotations

import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from agentforge.agents.checkpoint import InMemoryCheckpointStore
from agentforge.agents.runtime import AgentDependencies
from agentforge.agents.strategies.plan_and_execute import PlanAndExecuteStrategy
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
    StepDependency,
    TokenUsage,
    ToolError,
    ToolResult,
)
from agentforge.core.protocols import ModelProvider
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
        "strategy": "plan_and_execute",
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


def _deps(
    executor: FakeToolExecutor, tool_names: list[str], model: ModelProvider | None = None
) -> AgentDependencies:
    return AgentDependencies(
        model=model or FakeModelProvider(),
        tool_catalog=FakeToolCatalog([make_tool_definition(name) for name in tool_names]),
        tool_executor=executor,
        checkpoint_store=InMemoryCheckpointStore(),
    )


async def test_dependency_resolution_passes_real_prior_output_through_a_ref() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[
            PlanStep(step_id="s1", description="lookup", kind="tool_call", tool_name="lookup"),
            PlanStep(
                step_id="s2",
                description="use result",
                kind="tool_call",
                tool_name="use_result",
                tool_arguments={"id": {"$ref": "step:s1.output.id"}},
            ),
        ],
        dependencies=[StepDependency(step_id="s2", depends_on_step_id="s1")],
    )
    task = _task()
    state = _state(task, plan)

    received_id: dict[str, object] = {}

    async def lookup(invocation: object) -> ToolResult:
        return ToolResult(
            invocation_id=invocation.invocation_id,  # type: ignore[attr-defined]
            tool_name="lookup",
            ok=True,
            output={"id": "abc123"},
            latency_seconds=0.001,
        )

    async def use_result(invocation: object) -> ToolResult:
        received_id["id"] = invocation.arguments["id"]  # type: ignore[attr-defined]
        return ToolResult(
            invocation_id=invocation.invocation_id,  # type: ignore[attr-defined]
            tool_name="use_result",
            ok=True,
            output={},
            latency_seconds=0.001,
        )

    executor = FakeToolExecutor({"lookup": lookup, "use_result": use_result})
    deps = _deps(executor, ["lookup", "use_result"])

    final_state = await PlanAndExecuteStrategy().run(task, state, deps)

    assert final_state.status == "done"
    assert received_id["id"] == "abc123"


async def test_independent_steps_in_the_same_level_run_concurrently() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[
            PlanStep(step_id="a", description="a", kind="tool_call", tool_name="slow"),
            PlanStep(step_id="b", description="b", kind="tool_call", tool_name="slow"),
        ],
    )
    task = _task()
    state = _state(task, plan)

    async def slow(invocation: object) -> ToolResult:
        import asyncio

        await asyncio.sleep(0.2)
        return ToolResult(
            invocation_id=invocation.invocation_id,  # type: ignore[attr-defined]
            tool_name="slow",
            ok=True,
            output={},
            latency_seconds=0.2,
        )

    executor = FakeToolExecutor({"slow": slow})
    deps = _deps(executor, ["slow"])

    start = time.monotonic()
    final_state = await PlanAndExecuteStrategy().run(task, state, deps)
    elapsed = time.monotonic() - start

    assert final_state.status == "done"
    assert elapsed < 0.35


async def test_failed_step_triggers_one_bounded_replan_that_succeeds() -> None:
    first_plan: dict[str, Any] = {
        "steps": [
            {
                "step_id": "s1",
                "description": "try the flaky tool",
                "kind": "tool_call",
                "tool_name": "flaky_tool",
            }
        ]
    }
    second_plan = {
        "steps": [
            {
                "step_id": "s1",
                "description": "use the reliable tool instead",
                "kind": "tool_call",
                "tool_name": "reliable_tool",
            }
        ]
    }

    def _response(structured_output: dict[str, Any]) -> CompletionResponse:
        return CompletionResponse(
            text="",
            structured_output=structured_output,
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=10, completion_tokens=5),
            cost=CostEstimate(amount_usd=Decimal("0.001"), model_id="fake-model"),
            latency_seconds=0.01,
            model_id="fake-model",
            provider_name="fake",
        )

    model = FakeModelProvider(responses=[_response(first_plan), _response(second_plan)])
    task = _task()
    state = _state(task, ExecutionPlan(plan_id="p1", goal=task.goal))

    async def flaky(invocation: object) -> ToolResult:
        return ToolResult(
            invocation_id=invocation.invocation_id,  # type: ignore[attr-defined]
            tool_name="flaky_tool",
            ok=False,
            error=ToolError(code="upstream_error", message="boom", retryable=True),
            latency_seconds=0.001,
        )

    async def reliable(invocation: object) -> ToolResult:
        return ToolResult(
            invocation_id=invocation.invocation_id,  # type: ignore[attr-defined]
            tool_name="reliable_tool",
            ok=True,
            output={"ok": True},
            latency_seconds=0.001,
        )

    executor = FakeToolExecutor({"flaky_tool": flaky, "reliable_tool": reliable})
    deps = _deps(executor, ["flaky_tool", "reliable_tool"], model=model)

    final_state = await PlanAndExecuteStrategy().run(task, state, deps)

    assert final_state.status == "done"
    assert final_state.replan_rounds_used == 1
    assert final_state.plan.steps[0].tool_name == "reliable_tool"


async def test_resuming_a_partially_completed_plan_does_not_re_execute_done_steps() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[
            PlanStep(step_id="s1", description="a", kind="tool_call", tool_name="t", status="done"),
            PlanStep(step_id="s2", description="b", kind="tool_call", tool_name="t"),
        ],
    )
    task = _task()
    state = _state(task, plan, step_results={"s1": {"already": "done"}})

    executor = FakeToolExecutor()
    deps = _deps(executor, ["t"])

    final_state = await PlanAndExecuteStrategy().run(task, state, deps)

    assert final_state.status == "done"
    assert [inv.invocation_id for inv in executor.calls] == ["s2"]


async def test_budget_exhaustion_before_any_step_halts_without_calling_tools() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[PlanStep(step_id="s1", description="a", kind="tool_call", tool_name="t")],
    )
    task = _task(budget=_budget(max_steps=1))
    exhausted_budget = task.budget.model_copy(update={"spent_steps": 1})
    state = _state(task, plan, budget=exhausted_budget)

    executor = FakeToolExecutor()
    deps = _deps(executor, ["t"])

    final_state = await PlanAndExecuteStrategy().run(task, state, deps)

    assert final_state.status == "budget_exhausted"
    assert executor.calls == []


async def test_write_action_requiring_approval_halts_then_resumes_after_approval() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[
            PlanStep(step_id="s1", description="write", kind="tool_call", tool_name="write_action")
        ],
    )
    task = _task()
    state = _state(task, plan)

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
    deps = _deps(executor, ["write_action"])

    strategy = PlanAndExecuteStrategy()
    halted_state = await strategy.run(task, state, deps)
    assert halted_state.status == "awaiting_approval"
    assert halted_state.plan.steps[0].status == "awaiting_approval"

    approved_state = halted_state.model_copy(update={"status": "running"})
    final_state = await strategy.run(task, approved_state, deps)

    assert final_state.status == "done"
    assert final_state.plan.steps[0].status == "done"


async def test_reject_step_fails_the_pending_step_without_invoking_the_tool() -> None:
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

    executor = FakeToolExecutor()
    deps = _deps(executor, ["write_action"])

    strategy = PlanAndExecuteStrategy()
    final_state = await strategy.reject_step(task, state, deps)

    assert final_state.status == "failed"
    assert final_state.plan.steps[0].status == "failed"
    assert executor.calls == []


async def test_reject_step_is_a_no_op_when_nothing_is_pending() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[PlanStep(step_id="s1", description="a", kind="tool_call", tool_name="t")],
    )
    task = _task()
    state = _state(task, plan)
    deps = _deps(FakeToolExecutor(), ["t"])

    final_state = await PlanAndExecuteStrategy().reject_step(task, state, deps)

    assert final_state is state


class _FakeBudgetController:
    """Phase 11 test double: records every `allocate`/`record_spend` call, and
    triggers `should_stop` after a configurable number of DAG levels.
    """

    def __init__(
        self,
        *,
        model_tier: str = "fake-tier",
        retrieval_k: int = 7,
        use_rerank: bool = True,
        use_multi_hop: bool = True,
        stop_after_levels: int | None = None,
    ) -> None:
        self._model_tier = model_tier
        self._retrieval_k = retrieval_k
        self._use_rerank = use_rerank
        self._use_multi_hop = use_multi_hop
        self._stop_after_levels = stop_after_levels
        self._levels_seen = 0
        self.allocate_calls: list[str] = []
        self.record_spend_calls: list[str] = []

    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> StepBudget:
        self.allocate_calls.append(step.step_id)
        return StepBudget(
            model_tier=self._model_tier,
            retrieval_k=self._retrieval_k,
            use_rerank=self._use_rerank,
            use_multi_hop=self._use_multi_hop,
            max_tokens=256,
        )

    async def record_spend(
        self, task_id: str, step_id: str, usage: TokenUsage, cost_usd: float, seconds: float
    ) -> None:
        self.record_spend_calls.append(step_id)

    async def should_verify(self, task: AgentTask, state: AgentState) -> bool:
        return True

    async def should_stop(self, task: AgentTask, state: AgentState) -> tuple[bool, str]:
        self._levels_seen += 1
        if self._stop_after_levels is not None and self._levels_seen >= self._stop_after_levels:
            return True, "test budget controller requested an early stop"
        return False, ""


async def test_budget_controller_allocate_overrides_model_tier_and_records_spend() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[PlanStep(step_id="s1", description="reason", kind="model_call")],
    )
    task = _task()
    state = _state(task, plan)
    model = FakeModelProvider()
    controller = _FakeBudgetController()
    deps = AgentDependencies(
        model=model,
        tool_catalog=FakeToolCatalog([]),
        tool_executor=FakeToolExecutor(),
        checkpoint_store=InMemoryCheckpointStore(),
        budget_controller=controller,
    )

    final_state = await PlanAndExecuteStrategy().run(task, state, deps)

    assert final_state.status == "done"
    assert model.received_requests[0].model_id == "fake-tier"
    assert controller.allocate_calls == ["s1"]
    assert controller.record_spend_calls == ["s1"]


async def test_budget_controller_merges_retrieval_depth_into_tool_arguments() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[
            PlanStep(
                step_id="s1",
                description="search",
                kind="tool_call",
                tool_name="knowledge_retrieval",
                tool_arguments={"query": "what broke"},
            )
        ],
    )
    task = _task()
    state = _state(task, plan)
    executor = FakeToolExecutor()
    catalog = FakeToolCatalog([make_tool_definition("knowledge_retrieval", tags=["retrieval"])])
    deps = AgentDependencies(
        model=FakeModelProvider(),
        tool_catalog=catalog,
        tool_executor=executor,
        checkpoint_store=InMemoryCheckpointStore(),
        budget_controller=_FakeBudgetController(
            retrieval_k=9, use_rerank=True, use_multi_hop=False
        ),
    )

    final_state = await PlanAndExecuteStrategy().run(task, state, deps)

    assert final_state.status == "done"
    [invocation] = executor.calls
    assert invocation.arguments["query"] == "what broke"
    assert invocation.arguments["k"] == 9
    assert invocation.arguments["use_rerank"] is True
    assert invocation.arguments["use_multi_hop"] is False


async def test_budget_controller_should_stop_still_runs_a_ready_sink_step() -> None:
    """Early stop must not skip the plan's terminal step if it's actually ready to
    run — skipping it meant "done" sometimes meant no final answer (e.g. no
    `IncidentReport`) was ever produced. Here "b" is the sink (ready once "a" is
    done) and must still run; "c" is ready too but is *not* a sink ("d" depends on
    it) and must stay skipped, same as "d", which isn't even ready yet.
    """
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate",
        steps=[
            PlanStep(step_id="a", description="a", kind="tool_call", tool_name="t"),
            PlanStep(step_id="b", description="b", kind="tool_call", tool_name="t"),
            PlanStep(step_id="c", description="c", kind="tool_call", tool_name="t"),
            PlanStep(step_id="d", description="d", kind="tool_call", tool_name="t"),
        ],
        dependencies=[
            StepDependency(step_id="b", depends_on_step_id="a"),
            StepDependency(step_id="c", depends_on_step_id="a"),
            StepDependency(step_id="d", depends_on_step_id="c"),
        ],
    )
    task = _task()
    state = _state(task, plan)
    executor = FakeToolExecutor()
    controller = _FakeBudgetController(stop_after_levels=1)
    events: list[ExecutionEvent] = []

    async def on_event(event: ExecutionEvent) -> None:
        events.append(event)

    deps = AgentDependencies(
        model=FakeModelProvider(),
        tool_catalog=FakeToolCatalog([make_tool_definition("t")]),
        tool_executor=executor,
        checkpoint_store=InMemoryCheckpointStore(),
        on_event=on_event,
        budget_controller=controller,
    )

    final_state = await PlanAndExecuteStrategy().run(task, state, deps)
    steps_by_id = {s.step_id: s.status for s in final_state.plan.steps}

    assert final_state.status == "done"
    assert steps_by_id == {"a": "done", "b": "done", "c": "skipped", "d": "skipped"}
    assert [inv.invocation_id for inv in executor.calls] == ["a", "b"]
    assert any(event.event_type == "early_stop" for event in events)
