from __future__ import annotations

from datetime import UTC, datetime, timedelta

from agentforge.core.models import ExecutionEvent
from agentforge.observability.replay import build_timeline


def _event(event_id: str, occurred_at: datetime, *, step_id: str | None = None) -> ExecutionEvent:
    return ExecutionEvent(
        event_id=event_id,
        task_id="t1",
        event_type="step_started",
        occurred_at=occurred_at,
        step_id=step_id,
        summary=f"summary for {event_id}",
    )


def test_build_timeline_orders_events_by_occurred_at_even_if_given_out_of_order() -> None:
    base = datetime.now(UTC)
    first = _event("e1", base)
    second = _event("e2", base + timedelta(seconds=5))
    third = _event("e3", base + timedelta(seconds=10))

    lines = build_timeline([third, first, second])

    assert [line.split(" ", 1)[1] for line in lines] == [
        f"step_started: summary for {eid}" for eid in ("e1", "e2", "e3")
    ]


def test_build_timeline_includes_step_id_when_present() -> None:
    event = _event("e1", datetime.now(UTC), step_id="s1")
    lines = build_timeline([event])
    assert "[s1]" in lines[0]


def test_build_timeline_of_no_events_is_empty() -> None:
    assert build_timeline([]) == []
