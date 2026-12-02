"""Task and tenant isolation, proven end to end through `MemoryManager`'s
kind-specific APIs, not just the raw `MemoryStore`."""

from __future__ import annotations

from agentforge.memory.manager import MemoryManager
from agentforge.memory.store import InMemoryMemoryStore
from tests.unit.memory._fakes import FakeSimilarityIndex


def _manager() -> MemoryManager:
    return MemoryManager(InMemoryMemoryStore(), embedding_index=FakeSimilarityIndex())


async def test_working_memory_never_crosses_task_boundaries() -> None:
    manager = _manager()
    await manager.working.put(task_id="t1", key="secret", value="task-1-only")
    await manager.working.put(task_id="t2", key="secret", value="task-2-only")
    t1_state = await manager.working.get_task_state("t1")
    assert all(r.content == "task-1-only" for r in t1_state)


async def test_semantic_query_never_crosses_tenant_boundaries() -> None:
    manager = _manager()
    await manager.semantic.write_fact(
        content="tenant-a secret fact about cache bug",
        confidence=0.9,
        source_refs=["tool:search"],
        tenant_id="tenant-a",
    )
    await manager.semantic.write_fact(
        content="tenant-b secret fact about cache bug",
        confidence=0.9,
        source_refs=["tool:search"],
        tenant_id="tenant-b",
    )
    results_a = await manager.semantic.query("cache bug", tenant_id="tenant-a", k=10)
    assert all(r.tenant_id == "tenant-a" for r in results_a)
    assert not any("tenant-b" in r.content for r in results_a)


async def test_get_and_delete_respect_tenant_boundary() -> None:
    manager = _manager()
    record = await manager.semantic.write_fact(
        content="a fact only tenant-a should see",
        confidence=0.9,
        source_refs=["tool:search"],
        tenant_id="tenant-a",
    )
    assert await manager.store.get(record.record_id, tenant_id="tenant-b") is None
    await manager.store.delete(record.record_id, tenant_id="tenant-b")
    assert await manager.store.get(record.record_id, tenant_id="tenant-a") is not None


async def test_episodic_summaries_are_scoped_by_task_id() -> None:
    manager = _manager()
    await manager.write_episodic_summary(
        task_id="t1", goal="g1", summary="s1", status="done", source_refs=["tool:x"]
    )
    await manager.write_episodic_summary(
        task_id="t2", goal="g2", summary="s2", status="done", source_refs=["tool:x"]
    )
    t1_summaries = await manager.episodic.get_for_task("t1")
    assert len(t1_summaries) == 1
    assert t1_summaries[0].content == "s1"
