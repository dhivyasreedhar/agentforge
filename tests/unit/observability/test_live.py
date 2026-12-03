from __future__ import annotations

from datetime import UTC, datetime

from agentforge.core.models import ExecutionEvent
from agentforge.observability.live import build_redis_on_event


class _RecordingBus:
    def __init__(self) -> None:
        self.published: list[ExecutionEvent] = []

    async def publish(self, event: ExecutionEvent) -> None:
        self.published.append(event)


async def test_build_redis_on_event_publishes_every_event_it_is_called_with() -> None:
    bus = _RecordingBus()
    on_event = build_redis_on_event(bus)
    event = ExecutionEvent(
        event_id="e1",
        task_id="t1",
        event_type="task_started",
        occurred_at=datetime.now(UTC),
        summary="starting",
    )

    await on_event(event)

    assert bus.published == [event]
