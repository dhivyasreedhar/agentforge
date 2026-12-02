from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from agentforge.agents.checkpoint import InMemoryCheckpointStore
from agentforge.core.models import AgentState, Budget, ExecutionEvent, ExecutionPlan


def _state(task_id: str = "t1") -> AgentState:
    budget = Budget(total_tokens=100, total_usd=Decimal("1.00"), total_seconds=60.0, max_steps=5)
    return AgentState(
        task_id=task_id,
        status="running",
        plan=ExecutionPlan(plan_id=f"{task_id}-plan", goal="investigate"),
        budget=budget,
        strategy="react",
        model_id="fake-model",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )


async def test_save_and_load_state_round_trips() -> None:
    store = InMemoryCheckpointStore()
    state = _state()
    await store.save_state(state)
    loaded = await store.load_state("t1")
    assert loaded == state


async def test_load_state_returns_none_for_unknown_task() -> None:
    store = InMemoryCheckpointStore()
    assert await store.load_state("missing") is None


async def test_save_state_overwrites_the_previous_snapshot() -> None:
    store = InMemoryCheckpointStore()
    await store.save_state(_state())
    updated = _state().model_copy(update={"status": "done"})
    await store.save_state(updated)
    loaded = await store.load_state("t1")
    assert loaded is not None
    assert loaded.status == "done"


async def test_append_event_and_list_events_preserves_order() -> None:
    store = InMemoryCheckpointStore()
    for i in range(3):
        event = ExecutionEvent(
            event_id=f"e{i}",
            task_id="t1",
            event_type="step_started",
            occurred_at=datetime.now(UTC),
            summary=f"step {i}",
        )
        await store.append_event(event)
    events = await store.list_events("t1")
    assert [e.event_id for e in events] == ["e0", "e1", "e2"]


async def test_list_events_for_unknown_task_is_empty() -> None:
    store = InMemoryCheckpointStore()
    assert await store.list_events("missing") == []
