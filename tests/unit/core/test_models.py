from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from agentforge.core.models import (
    AgentTask,
    Budget,
    ExecutionPlan,
    MemoryQuery,
    MemoryRecord,
    PlanStep,
    StepDependency,
    TokenUsage,
    ToolResult,
)


def test_token_usage_total() -> None:
    usage = TokenUsage(prompt_tokens=100, completion_tokens=50)
    assert usage.total_tokens == 150


def test_token_usage_rejects_negative() -> None:
    with pytest.raises(ValidationError):
        TokenUsage(prompt_tokens=-1, completion_tokens=0)


def test_budget_remaining_and_exhaustion() -> None:
    budget = Budget(
        total_tokens=1000,
        total_usd=Decimal("1.00"),
        total_seconds=60.0,
        max_steps=10,
        spent_tokens=400,
        spent_usd=Decimal("0.25"),
        spent_seconds=10.0,
        spent_steps=2,
    )
    assert budget.remaining_tokens == 600
    assert budget.remaining_usd == Decimal("0.75")
    assert budget.remaining_seconds == 50.0
    assert budget.remaining_steps == 8
    assert budget.is_exhausted is False


def test_budget_is_exhausted_when_any_dimension_hits_total() -> None:
    budget = Budget(
        total_tokens=1000,
        total_usd=Decimal("1.00"),
        total_seconds=60.0,
        max_steps=10,
        spent_tokens=1000,
    )
    assert budget.is_exhausted is True


def test_budget_is_exhausted_when_max_steps_reached() -> None:
    budget = Budget(
        total_tokens=1000, total_usd=Decimal("1.00"), total_seconds=60.0, max_steps=3, spent_steps=3
    )
    assert budget.is_exhausted is True


def test_budget_rejects_negative_total() -> None:
    with pytest.raises(ValidationError):
        Budget(total_tokens=-1, total_usd=Decimal("1.00"), total_seconds=60.0, max_steps=10)


def test_tool_result_defaults() -> None:
    result = ToolResult(invocation_id="inv-1", tool_name="noop", ok=True, latency_seconds=0.0)
    assert result.output == {}
    assert result.error is None
    assert result.attempt == 1
    assert result.idempotent_hit is False
    assert result.resolved_refs == {}


def test_plan_step_defaults() -> None:
    step = PlanStep(step_id="s1", description="read config", kind="tool_call")
    assert step.status == "pending"
    assert step.tool_arguments is None


def test_execution_plan_holds_steps_and_dependencies() -> None:
    plan = ExecutionPlan(
        plan_id="p1",
        goal="investigate the issue",
        steps=[
            PlanStep(step_id="s1", description="list issues", kind="tool_call"),
            PlanStep(step_id="s2", description="summarize", kind="model_call"),
        ],
        dependencies=[StepDependency(step_id="s2", depends_on_step_id="s1")],
    )
    assert plan.version == 1
    assert [s.step_id for s in plan.steps] == ["s1", "s2"]
    assert plan.dependencies[0].depends_on_step_id == "s1"


def test_agent_task_requires_budget_and_model_id() -> None:
    budget = Budget(total_tokens=1000, total_usd=Decimal("1.00"), total_seconds=60.0, max_steps=10)
    task = AgentTask(
        task_id="t1",
        goal="find the root cause",
        strategy="react",
        budget=budget,
        model_id="llama3.2:3b",
        created_at=datetime.now(UTC),
    )
    assert task.max_replan_rounds == 3


def test_memory_record_defaults() -> None:
    now = datetime.now(UTC)
    record = MemoryRecord(
        record_id="m1", kind="semantic", content="fact", created_at=now, updated_at=now
    )
    assert record.confidence == 1.0
    assert record.source_refs == []
    assert record.status == "active"
    assert record.version == 1
    assert record.supersedes_record_id is None


def test_memory_record_rejects_confidence_out_of_range() -> None:
    now = datetime.now(UTC)
    with pytest.raises(ValidationError):
        MemoryRecord(
            record_id="m1",
            kind="semantic",
            content="fact",
            confidence=1.5,
            created_at=now,
            updated_at=now,
        )


def test_memory_query_defaults() -> None:
    query = MemoryQuery()
    assert query.kind is None
    assert query.k == 10
    assert query.include_expired is False
