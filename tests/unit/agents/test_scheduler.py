from __future__ import annotations

import pytest

from agentforge.agents.scheduler import ready_steps, topological_levels, validate_plan
from agentforge.core.errors import PlanningError
from agentforge.core.models import ExecutionPlan, PlanStep, StepDependency


def _plan(steps: list[PlanStep], dependencies: list[StepDependency] | None = None) -> ExecutionPlan:
    return ExecutionPlan(
        plan_id="p1", goal="investigate", steps=steps, dependencies=dependencies or []
    )


def test_topological_levels_groups_independent_steps_and_orders_dependents_after() -> None:
    plan = _plan(
        [
            PlanStep(step_id="b", description="b", kind="tool_call", tool_name="t"),
            PlanStep(step_id="a", description="a", kind="tool_call", tool_name="t"),
            PlanStep(step_id="c", description="c", kind="model_call"),
        ],
        [
            StepDependency(step_id="c", depends_on_step_id="a"),
            StepDependency(step_id="c", depends_on_step_id="b"),
        ],
    )
    levels = topological_levels(plan)
    assert levels == [["a", "b"], ["c"]]


def test_topological_levels_raises_on_cycle() -> None:
    plan = _plan(
        [
            PlanStep(step_id="a", description="a", kind="model_call"),
            PlanStep(step_id="b", description="b", kind="model_call"),
        ],
        [
            StepDependency(step_id="a", depends_on_step_id="b"),
            StepDependency(step_id="b", depends_on_step_id="a"),
        ],
    )
    with pytest.raises(PlanningError, match="cyclic"):
        topological_levels(plan)


def test_validate_plan_raises_on_dependency_to_unknown_step() -> None:
    plan = _plan(
        [PlanStep(step_id="a", description="a", kind="model_call")],
        [StepDependency(step_id="a", depends_on_step_id="missing")],
    )
    with pytest.raises(PlanningError, match="unknown step_id"):
        validate_plan(plan)


def test_validate_plan_accepts_a_real_dag() -> None:
    plan = _plan(
        [
            PlanStep(step_id="a", description="a", kind="model_call"),
            PlanStep(step_id="b", description="b", kind="model_call"),
        ],
        [StepDependency(step_id="b", depends_on_step_id="a")],
    )
    validate_plan(plan)  # must not raise


def test_ready_steps_only_returns_steps_whose_dependencies_are_satisfied() -> None:
    plan = _plan(
        [
            PlanStep(step_id="a", description="a", kind="model_call", status="done"),
            PlanStep(step_id="b", description="b", kind="model_call", status="pending"),
            PlanStep(step_id="c", description="c", kind="model_call", status="pending"),
        ],
        [
            StepDependency(step_id="b", depends_on_step_id="a"),
            StepDependency(step_id="c", depends_on_step_id="b"),
        ],
    )
    assert ready_steps(plan, completed_step_ids={"a"}) == ["b"]


def test_ready_steps_skips_already_terminal_steps() -> None:
    plan = _plan(
        [
            PlanStep(step_id="a", description="a", kind="model_call", status="done"),
            PlanStep(step_id="b", description="b", kind="model_call", status="failed"),
        ]
    )
    assert ready_steps(plan, completed_step_ids={"a"}) == []
