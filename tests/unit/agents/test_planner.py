from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from agentforge.agents.planner import StructuredPlanner
from agentforge.core.errors import PlanningError, StructuredOutputValidationError
from agentforge.core.models import CompletionResponse, CostEstimate, ExecutionPlan, TokenUsage
from tests.fakes import FakeModelProvider
from tests.unit.agents._fakes import FakeToolCatalog, make_tool_definition


def _response(structured_output: dict[str, Any] | None) -> CompletionResponse:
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


_VALID_PLAN: dict[str, Any] = {
    "steps": [
        {"step_id": "s1", "description": "search", "kind": "tool_call", "tool_name": "search"},
        {
            "step_id": "s2",
            "description": "summarize",
            "kind": "model_call",
            "depends_on": ["s1"],
        },
    ]
}


async def test_plan_builds_a_valid_execution_plan_from_structured_output() -> None:
    model = FakeModelProvider(responses=[_response(_VALID_PLAN)])
    catalog = FakeToolCatalog([make_tool_definition("search")])
    planner = StructuredPlanner(model=model, model_id="fake-model", tool_catalog=catalog)

    plan = await planner.plan("find the bug", [])

    assert isinstance(plan, ExecutionPlan)
    assert plan.goal == "find the bug"
    assert [s.step_id for s in plan.steps] == ["s1", "s2"]
    assert plan.dependencies[0].depends_on_step_id == "s1"
    assert plan.version == 1


async def test_plan_tolerates_tool_name_nested_inside_tool_arguments() -> None:
    """A real, reproducible quirk observed live against llama3.2:3b: it sometimes
    nests tool_name inside tool_arguments instead of as a sibling field.
    """

    nested_plan: dict[str, Any] = {
        "steps": [
            {
                "step_id": "s1",
                "description": "search",
                "kind": "tool_call",
                "tool_arguments": {"tool_name": "search", "query": "x"},
            }
        ]
    }
    model = FakeModelProvider(responses=[_response(nested_plan)])
    catalog = FakeToolCatalog([make_tool_definition("search")])
    planner = StructuredPlanner(model=model, model_id="fake-model", tool_catalog=catalog)

    plan = await planner.plan("find the bug", [])

    assert plan.steps[0].tool_name == "search"
    assert plan.steps[0].tool_arguments == {"query": "x"}


async def test_plan_tolerates_step_id_used_as_tool_name_with_null_tool_name() -> None:
    """A second real, reproducible quirk observed live against llama3.2:3b: it
    sometimes names the step_id after the tool itself and leaves tool_name null,
    as if naming the step were enough.
    """

    plan_with_null_tool_name: dict[str, Any] = {
        "steps": [
            {
                "step_id": "search",
                "description": "search for the bug",
                "kind": "tool_call",
                "tool_name": None,
            }
        ]
    }
    model = FakeModelProvider(responses=[_response(plan_with_null_tool_name)])
    catalog = FakeToolCatalog([make_tool_definition("search")])
    planner = StructuredPlanner(model=model, model_id="fake-model", tool_catalog=catalog)

    plan = await planner.plan("find the bug", [])

    assert plan.steps[0].tool_name == "search"


async def test_plan_rejects_a_step_naming_an_unknown_tool() -> None:
    bad_plan: dict[str, Any] = {
        "steps": [
            {"step_id": "s1", "description": "x", "kind": "tool_call", "tool_name": "nonexistent"}
        ]
    }
    model = FakeModelProvider(responses=[_response(bad_plan)])
    catalog = FakeToolCatalog([make_tool_definition("search")])
    planner = StructuredPlanner(model=model, model_id="fake-model", tool_catalog=catalog)

    with pytest.raises(PlanningError, match="unknown tool"):
        await planner.plan("find the bug", [])


async def test_plan_rejects_a_cyclic_plan() -> None:
    cyclic_plan: dict[str, Any] = {
        "steps": [
            {"step_id": "s1", "description": "a", "kind": "model_call", "depends_on": ["s2"]},
            {"step_id": "s2", "description": "b", "kind": "model_call", "depends_on": ["s1"]},
        ]
    }
    model = FakeModelProvider(responses=[_response(cyclic_plan)])
    catalog = FakeToolCatalog([])
    planner = StructuredPlanner(model=model, model_id="fake-model", tool_catalog=catalog)

    with pytest.raises(PlanningError, match="cyclic"):
        await planner.plan("find the bug", [])


async def test_plan_raises_when_model_returns_no_structured_output() -> None:
    model = FakeModelProvider(responses=[_response(None)])
    catalog = FakeToolCatalog([])
    planner = StructuredPlanner(model=model, model_id="fake-model", tool_catalog=catalog)

    with pytest.raises(StructuredOutputValidationError):
        await planner.plan("find the bug", [])


async def test_replan_preserves_plan_id_and_bumps_version() -> None:
    model = FakeModelProvider(responses=[_response(_VALID_PLAN)])
    catalog = FakeToolCatalog([make_tool_definition("search")])
    planner = StructuredPlanner(model=model, model_id="fake-model", tool_catalog=catalog)
    original = ExecutionPlan(plan_id="original-plan", goal="find the bug", version=2)

    revised = await planner.replan(original, [])

    assert revised.plan_id == "original-plan"
    assert revised.version == 3
