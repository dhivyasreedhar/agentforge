from __future__ import annotations

from agentforge.core.models import MemoryQuery
from agentforge.memory.manager import MemoryManager
from agentforge.memory.store import InMemoryMemoryStore
from tests.unit.memory._fakes import FakeSimilarityIndex


def _manager() -> MemoryManager:
    return MemoryManager(InMemoryMemoryStore(), embedding_index=FakeSimilarityIndex())


async def test_manager_exposes_all_five_kind_apis() -> None:
    manager = _manager()
    assert manager.working is not None
    assert manager.session is not None
    assert manager.episodic is not None
    assert manager.semantic is not None
    assert manager.procedural is not None


async def test_write_episodic_summary_delegates_to_episodic() -> None:
    manager = _manager()
    record = await manager.write_episodic_summary(
        task_id="t1",
        goal="find the bug",
        summary="fixed a null pointer",
        status="done",
        source_refs=["tool:search"],
    )
    assert record.kind == "episodic"
    for_task = await manager.episodic.get_for_task("t1")
    assert len(for_task) == 1


async def test_manager_shares_one_store_across_kinds() -> None:
    manager = _manager()
    await manager.working.put(task_id="t1", key="a", value="1")
    await manager.semantic.write_fact(
        content="a validated fact about the system", confidence=0.9, source_refs=["tool:search"]
    )
    all_records = await manager.store.query(MemoryQuery(k=10))
    assert len(all_records) == 2
