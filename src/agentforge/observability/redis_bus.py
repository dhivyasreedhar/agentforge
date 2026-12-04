"""Thin wrapper over `redis.asyncio` for fanning out `ExecutionEvent`s — observability's
first real use of Redis in this project (previously only scaffolded in
`docker-compose.yml`/`Settings.redis_url`, never actually imported). One pub/sub
channel per `task_id` (`events:<task_id>`): a client subscribing before a task starts
sees every event published from that point on, in publish order — Redis pub/sub
itself guarantees per-channel ordering and immediate (non-buffered) delivery to
subscribers connected at publish time, which is exactly what `ARCHITECTURE.md`'s
"a client connected before a task starts sees step-level events live, in order"
exit criterion needs. This is explicitly *not* a replay mechanism — a subscriber
that connects after an event was published never sees it; `replay.py`, reading the
`CheckpointStore`'s durable event log, is the separate mechanism for that.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import redis.asyncio as redis
from redis.asyncio.client import PubSub

from agentforge.core.models import ExecutionEvent


def _channel(task_id: str) -> str:
    return f"events:{task_id}"


class RedisEventBus:
    def __init__(self, url: str) -> None:
        # redis-py ships `py.typed`, but `from_url` and `PubSub.aclose` (below) are
        # themselves untyped at runtime (decorator-erased signatures) in the
        # installed version — verified via mypy; no stub package fixes this.
        self._client: redis.Redis = redis.from_url(url)  # type: ignore[no-untyped-call]

    async def publish(self, event: ExecutionEvent) -> None:
        await self._client.publish(_channel(event.task_id), event.model_dump_json())

    async def open_subscription(self, task_id: str) -> PubSub:
        """Subscribes and waits for Redis to confirm it before returning, so a
        caller that then reads a durable backfill (e.g. the SSE route) is
        guaranteed not to miss anything published in between — splitting this
        out of `subscribe` is what makes that ordering possible; `subscribe`
        itself still does both steps together for callers that don't need it.
        """
        pubsub = self._client.pubsub()
        await pubsub.subscribe(_channel(task_id))
        return pubsub

    async def listen(self, pubsub: PubSub, task_id: str) -> AsyncIterator[ExecutionEvent]:
        try:
            async for message in pubsub.listen():
                if message["type"] != "message":
                    continue
                yield ExecutionEvent.model_validate_json(message["data"])
        finally:
            await pubsub.unsubscribe(_channel(task_id))
            await pubsub.aclose()  # type: ignore[no-untyped-call]

    async def subscribe(self, task_id: str) -> AsyncIterator[ExecutionEvent]:
        pubsub = await self.open_subscription(task_id)
        async for event in self.listen(pubsub, task_id):
            yield event

    async def aclose(self) -> None:
        await self._client.aclose()
