"""Consistent `ExecutionEvent` construction and dispatch — the one place every event
gets its id and timestamp from, and the one place an event is both persisted to the
`CheckpointStore`'s append-only log and forwarded to a live `on_event` observer, so
every strategy emits events identically.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from agentforge.core.models import ExecutionEvent, ExecutionEventType

if TYPE_CHECKING:
    from agentforge.agents.runtime import AgentDependencies


def build_event(
    task_id: str,
    event_type: ExecutionEventType,
    summary: str,
    *,
    step_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> ExecutionEvent:
    return ExecutionEvent(
        event_id=str(uuid4()),
        task_id=task_id,
        event_type=event_type,
        occurred_at=datetime.now(UTC),
        step_id=step_id,
        summary=summary,
        data=data or {},
    )


async def emit(deps: AgentDependencies, event: ExecutionEvent) -> None:
    await deps.checkpoint_store.append_event(event)
    if deps.on_event is not None:
        await deps.on_event(event)
