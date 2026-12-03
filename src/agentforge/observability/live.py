"""Bridges a `RedisEventBus` into the `OnEvent` callback shape `agents.runtime`
already defines (`Callable[[ExecutionEvent], Awaitable[None]]`) — inlined rather
than imported from `agents.runtime` so `observability` stays independent of
`agents` per `ARCHITECTURE.md` Section 3 (only `agents/sdk.py`, the composition
root, is allowed to import both and wire them together). No change to
`AgentDependencies` itself was needed for this: `on_event` was already a general
hook (built for exactly this kind of use), just never wired to anything beyond
tests until now.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from agentforge.core.models import ExecutionEvent
from agentforge.observability.redis_bus import RedisEventBus


def build_redis_on_event(bus: RedisEventBus) -> Callable[[ExecutionEvent], Awaitable[None]]:
    async def on_event(event: ExecutionEvent) -> None:
        await bus.publish(event)

    return on_event
