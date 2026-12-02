"""Found and fixed while live-testing the CLI's `delete` command against real
Postgres+Qdrant: deleting through the raw `MemoryStore` alone leaves an orphaned
vector in the similarity index. `MemoryManager.delete()` is the fix — it cleans up
both.
"""

from __future__ import annotations

from agentforge.memory.manager import MemoryManager
from agentforge.memory.store import InMemoryMemoryStore
from tests.unit.memory._fakes import FakeSimilarityIndex


async def test_delete_removes_record_and_its_vector() -> None:
    index = FakeSimilarityIndex()
    manager = MemoryManager(InMemoryMemoryStore(), embedding_index=index)
    record = await manager.semantic.write_fact(
        content="cartservice has a cache bug", confidence=0.9, source_refs=["tool:search"]
    )

    deleted = await manager.delete(record.record_id)
    assert deleted is not None
    assert await manager.get(record.record_id) is None
    assert record.record_id not in index._vectors  # type: ignore[attr-defined]


async def test_delete_of_unknown_record_returns_none() -> None:
    manager = MemoryManager(InMemoryMemoryStore(), embedding_index=FakeSimilarityIndex())
    assert await manager.delete("missing") is None


async def test_delete_respects_tenant_boundary() -> None:
    manager = MemoryManager(InMemoryMemoryStore(), embedding_index=FakeSimilarityIndex())
    record = await manager.semantic.write_fact(
        content="a tenant-scoped fact",
        confidence=0.9,
        source_refs=["tool:search"],
        tenant_id="tenant-a",
    )
    assert await manager.delete(record.record_id, tenant_id="tenant-b") is None
    assert await manager.get(record.record_id, tenant_id="tenant-a") is not None
