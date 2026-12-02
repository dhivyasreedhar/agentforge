from __future__ import annotations

from decimal import Decimal

from agentforge.agents.budget import exhausted_dimension, record_step_spend
from agentforge.core.models import Budget, TokenUsage


def _budget(**overrides: object) -> Budget:
    defaults: dict[str, object] = {
        "total_tokens": 1000,
        "total_usd": Decimal("1.00"),
        "total_seconds": 60.0,
        "max_steps": 10,
    }
    defaults.update(overrides)
    return Budget(**defaults)  # type: ignore[arg-type]


def test_record_step_spend_accumulates_all_four_dimensions() -> None:
    budget = _budget()
    spent = record_step_spend(
        budget,
        usage=TokenUsage(prompt_tokens=100, completion_tokens=50),
        cost_usd=Decimal("0.10"),
        seconds=2.5,
    )
    assert spent.spent_tokens == 150
    assert spent.spent_usd == Decimal("0.10")
    assert spent.spent_seconds == 2.5
    assert spent.spent_steps == 1


def test_record_step_spend_with_no_usage_still_counts_one_step() -> None:
    budget = _budget()
    spent = record_step_spend(budget)
    assert spent.spent_tokens == 0
    assert spent.spent_steps == 1


def test_exhausted_dimension_returns_none_when_nothing_is_exhausted() -> None:
    assert exhausted_dimension(_budget()) is None


def test_exhausted_dimension_reports_max_steps() -> None:
    assert exhausted_dimension(_budget(max_steps=3, spent_steps=3)) == "max_steps"


def test_exhausted_dimension_reports_total_tokens() -> None:
    assert exhausted_dimension(_budget(total_tokens=100, spent_tokens=100)) == "total_tokens"


def test_exhausted_dimension_reports_total_usd() -> None:
    assert (
        exhausted_dimension(_budget(total_usd=Decimal("0.50"), spent_usd=Decimal("0.50")))
        == "total_usd"
    )


def test_exhausted_dimension_reports_total_seconds() -> None:
    assert exhausted_dimension(_budget(total_seconds=10.0, spent_seconds=10.0)) == "total_seconds"
