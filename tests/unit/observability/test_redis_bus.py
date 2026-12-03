from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

import agentforge.observability.redis_bus as redis_bus_module
from agentforge.core.models import ExecutionEvent
from agentforge.observability.redis_bus import RedisEventBus


class _FakePubSub:
    def __init__(self, broker: _FakeBroker) -> None:
        self._broker = broker
        self._channel: str | None = None
        self._queue: asyncio.Queue[dict[str, object]] = asyncio.Queue()

    async def subscribe(self, channel: str) -> None:
        self._channel = channel
        self._broker.register(channel, self._queue)

    async def listen(self):
        yield {"type": "subscribe", "channel": self._channel, "data": 1}
        while True:
            message = await self._queue.get()
            yield message

    async def unsubscribe(self, channel: str) -> None:
        self._broker.unregister(channel, self._queue)

    async def aclose(self) -> None:
        pass


class _FakeBroker:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, object]]]] = {}

    def register(self, channel: str, queue: asyncio.Queue[dict[str, object]]) -> None:
        self._subscribers.setdefault(channel, []).append(queue)

    def unregister(self, channel: str, queue: asyncio.Queue[dict[str, object]]) -> None:
        self._subscribers.get(channel, []).remove(queue)

    async def publish(self, channel: str, data: str) -> None:
        for queue in self._subscribers.get(channel, []):
            await queue.put({"type": "message", "channel": channel, "data": data})


class _FakeRedis:
    def __init__(self, broker: _FakeBroker) -> None:
        self._broker = broker

    async def publish(self, channel: str, data: str) -> None:
        await self._broker.publish(channel, data)

    def pubsub(self, **_kwargs: object) -> _FakePubSub:
        return _FakePubSub(self._broker)

    async def aclose(self) -> None:
        pass


@pytest.fixture
def fake_bus(monkeypatch: pytest.MonkeyPatch) -> RedisEventBus:
    broker = _FakeBroker()
    monkeypatch.setattr(redis_bus_module.redis, "from_url", lambda _url: _FakeRedis(broker))
    return RedisEventBus("redis://fake")


def _event(task_id: str = "t1") -> ExecutionEvent:
    return ExecutionEvent(
        event_id="e1",
        task_id=task_id,
        event_type="step_started",
        occurred_at=datetime.now(UTC),
        summary="doing a thing",
    )


async def test_subscribe_receives_a_published_event_for_its_own_task(
    fake_bus: RedisEventBus,
) -> None:
    subscription = fake_bus.subscribe("t1")
    received_first = asyncio.ensure_future(anext(subscription))
    await asyncio.sleep(0)  # let the subscribe() call register before we publish
    await fake_bus.publish(_event("t1"))

    received = await received_first
    assert received.event_id == "e1"
    assert received.task_id == "t1"
    await subscription.aclose()


async def test_subscribe_does_not_receive_a_different_tasks_event(
    fake_bus: RedisEventBus,
) -> None:
    subscription = fake_bus.subscribe("t1")
    received_first = asyncio.ensure_future(anext(subscription))
    await asyncio.sleep(0)
    await fake_bus.publish(_event("t2"))

    assert not received_first.done()
    received_first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await received_first
    await subscription.aclose()
