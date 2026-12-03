"""Real Redis pub/sub for `RedisEventBus` — the fake-broker unit tests
(`tests/unit/observability/test_redis_bus.py`) prove the logic; this proves the real
`redis.asyncio` wire protocol actually round-trips an `ExecutionEvent`.

Requires `docker compose --profile infra up -d redis` (host port 6379). Skipped by
default.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from agentforge.core.models import ExecutionEvent
from agentforge.observability.redis_bus import RedisEventBus

REDIS_URL = "redis://localhost:6379/0"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_subscribe_receives_a_published_event_against_the_real_redis() -> None:
    bus = RedisEventBus(REDIS_URL)
    try:
        subscription = bus.subscribe("live-t1")
        received = asyncio.ensure_future(anext(subscription))
        await asyncio.sleep(0.2)  # give the real subscribe() time to register

        event = ExecutionEvent(
            event_id="live-e1",
            task_id="live-t1",
            event_type="task_started",
            occurred_at=datetime.now(UTC),
            summary="a real live event",
        )
        await bus.publish(event)

        result = await asyncio.wait_for(received, timeout=5.0)
        assert result == event
        await subscription.aclose()
    finally:
        await bus.aclose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_a_subscriber_connected_before_publish_sees_events_live_and_in_order() -> None:
    bus = RedisEventBus(REDIS_URL)
    try:
        subscription = bus.subscribe("live-t2")

        async def _collect(n: int) -> list[ExecutionEvent]:
            collected = []
            async for event in subscription:
                collected.append(event)
                if len(collected) == n:
                    return collected
            return collected

        collector = asyncio.ensure_future(_collect(3))
        await asyncio.sleep(0.2)

        for i in range(3):
            await bus.publish(
                ExecutionEvent(
                    event_id=f"live-e{i}",
                    task_id="live-t2",
                    event_type="step_started",
                    occurred_at=datetime.now(UTC),
                    summary=f"step {i}",
                )
            )

        events = await asyncio.wait_for(collector, timeout=5.0)
        assert [e.event_id for e in events] == ["live-e0", "live-e1", "live-e2"]
        await subscription.aclose()
    finally:
        await bus.aclose()
