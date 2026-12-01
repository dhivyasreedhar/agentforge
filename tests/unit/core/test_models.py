from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from agentforge.core.models import (
    Budget,
    InvestigationRun,
    Plan,
    PlanNode,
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
        spent_tokens=400,
        spent_usd=Decimal("0.25"),
        spent_seconds=10.0,
    )
    assert budget.remaining_tokens == 600
    assert budget.remaining_usd == Decimal("0.75")
    assert budget.remaining_seconds == 50.0
    assert budget.is_exhausted is False


def test_budget_is_exhausted_when_any_dimension_hits_total() -> None:
    budget = Budget(
        total_tokens=1000,
        total_usd=Decimal("1.00"),
        total_seconds=60.0,
        spent_tokens=1000,
    )
    assert budget.is_exhausted is True


def test_budget_rejects_negative_total() -> None:
    with pytest.raises(ValidationError):
        Budget(total_tokens=-1, total_usd=Decimal("1.00"), total_seconds=60.0)


def test_tool_result_defaults() -> None:
    result = ToolResult(invocation_id="inv-1", tool_name="noop", ok=True, latency_seconds=0.0)
    assert result.output == {}
    assert result.error is None
    assert result.attempt == 1
    assert result.idempotent_hit is False
    assert result.resolved_refs == {}


def test_plan_node_depends_on_defaults_empty() -> None:
    node = PlanNode(node_id="n1", goal="read config")
    assert node.depends_on == []
    assert node.status == "pending"


def test_investigation_run_requires_plan_and_budget() -> None:
    plan = Plan(nodes=[PlanNode(node_id="n1", goal="check traces")])
    budget = Budget(total_tokens=1000, total_usd=Decimal("1.00"), total_seconds=60.0)
    run = InvestigationRun(
        run_id="run-1",
        plan=plan,
        budget=budget,
        created_at=datetime.now(UTC),
    )
    assert run.status == "running"
    assert run.plan.nodes[0].node_id == "n1"
