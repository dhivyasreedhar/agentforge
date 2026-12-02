from __future__ import annotations

from agentforge.memory.store import InMemoryMemoryStore
from agentforge.memory.working import WorkingMemory


async def test_put_and_get_task_state() -> None:
    working = WorkingMemory(InMemoryMemoryStore())
    await working.put(task_id="t1", key="step1_result", value="42")
    records = await working.get_task_state("t1")
    assert len(records) == 1
    assert records[0].content == "42"
    assert records[0].metadata["key"] == "step1_result"
    assert records[0].kind == "working"


async def test_working_memory_is_scoped_by_task_id() -> None:
    working = WorkingMemory(InMemoryMemoryStore())
    await working.put(task_id="t1", key="a", value="1")
    await working.put(task_id="t2", key="b", value="2")
    assert len(await working.get_task_state("t1")) == 1
    assert len(await working.get_task_state("t2")) == 1


async def test_clear_removes_all_records_for_a_task() -> None:
    working = WorkingMemory(InMemoryMemoryStore())
    await working.put(task_id="t1", key="a", value="1")
    await working.put(task_id="t1", key="b", value="2")
    await working.clear("t1")
    assert await working.get_task_state("t1") == []


async def test_put_sets_an_expiry() -> None:
    working = WorkingMemory(InMemoryMemoryStore())
    record = await working.put(task_id="t1", key="a", value="1")
    assert record.expires_at is not None
