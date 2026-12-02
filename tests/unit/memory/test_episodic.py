from __future__ import annotations

from agentforge.memory.episodic import EpisodicMemory
from agentforge.memory.store import InMemoryMemoryStore
from tests.unit.memory._fakes import FakeSimilarityIndex


async def test_write_summary_and_get_for_task() -> None:
    episodic = EpisodicMemory(InMemoryMemoryStore(), embedding_index=FakeSimilarityIndex())
    await episodic.write_summary(
        task_id="t1",
        goal="find the bug",
        summary="the bug was a null pointer in cart cache",
        status="done",
        source_refs=["tool:search"],
    )
    records = await episodic.get_for_task("t1")
    assert len(records) == 1
    assert records[0].metadata["goal"] == "find the bug"
    assert records[0].metadata["status"] == "done"


async def test_query_similar_finds_a_related_past_investigation() -> None:
    episodic = EpisodicMemory(InMemoryMemoryStore(), embedding_index=FakeSimilarityIndex())
    await episodic.write_summary(
        task_id="t1",
        goal="cart error",
        summary="cartservice null pointer in cache lookup",
        status="done",
        source_refs=["tool:search"],
    )
    await episodic.write_summary(
        task_id="t2",
        goal="weather",
        summary="unrelated weather forecasting error",
        status="done",
        source_refs=["tool:search"],
    )
    results = await episodic.query_similar("why is cartservice throwing a null error", k=1)
    assert len(results) == 1
    assert results[0].task_id == "t1"


async def test_query_similar_without_index_returns_empty() -> None:
    episodic = EpisodicMemory(InMemoryMemoryStore())
    results = await episodic.query_similar("anything")
    assert results == []
