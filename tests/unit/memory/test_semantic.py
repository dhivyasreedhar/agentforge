from __future__ import annotations

import pytest

from agentforge.core.errors import MemoryWriteRejectedError
from agentforge.memory.semantic import SemanticMemory
from agentforge.memory.store import InMemoryMemoryStore
from agentforge.memory.write_policy import MemoryWritePolicy
from tests.unit.memory._fakes import FakeSimilarityIndex


def _memory() -> SemanticMemory:
    return SemanticMemory(
        InMemoryMemoryStore(),
        write_policy=MemoryWritePolicy(min_confidence=0.6),
        embedding_index=FakeSimilarityIndex(),
    )


async def test_write_fact_rejects_ungrounded_claim() -> None:
    semantic = _memory()
    with pytest.raises(MemoryWriteRejectedError):
        await semantic.write_fact(content="the sky is blue", confidence=0.9, source_refs=[])


async def test_write_fact_rejects_low_confidence() -> None:
    semantic = _memory()
    with pytest.raises(MemoryWriteRejectedError):
        await semantic.write_fact(
            content="cartservice has a null pointer bug",
            confidence=0.1,
            source_refs=["tool:search"],
        )


async def test_write_fact_accepts_grounded_high_confidence_claim() -> None:
    semantic = _memory()
    record = await semantic.write_fact(
        content="cartservice has a null pointer bug in cache lookup",
        confidence=0.9,
        source_refs=["tool:search"],
    )
    assert record.status == "active"
    assert record.version == 1


async def test_write_fact_exact_duplicate_is_a_no_op() -> None:
    semantic = _memory()
    first = await semantic.write_fact(
        content="cartservice has a null pointer bug in cache lookup",
        confidence=0.9,
        source_refs=["tool:search"],
    )
    second = await semantic.write_fact(
        content="cartservice has a null pointer bug in cache lookup",
        confidence=0.95,
        source_refs=["tool:search_again"],
    )
    assert second.record_id == first.record_id


async def test_write_fact_contradiction_supersedes_prior_record() -> None:
    semantic = _memory()
    first = await semantic.write_fact(
        content="cartservice null pointer cache bug error",
        confidence=0.9,
        source_refs=["tool:search"],
    )
    second = await semantic.write_fact(
        content="cartservice null pointer cache bug error timeout",
        confidence=0.9,
        source_refs=["tool:search_v2"],
    )
    assert second.record_id != first.record_id
    assert second.supersedes_record_id == first.record_id
    assert second.version == first.version + 1

    store = semantic._store  # type: ignore[attr-defined]
    superseded = await store.get(first.record_id)
    assert superseded is not None
    assert superseded.status == "superseded"


async def test_query_ranks_relevant_facts_above_unrelated_ones() -> None:
    semantic = _memory()
    await semantic.write_fact(
        content="cartservice throws a null pointer in cache lookup",
        confidence=0.9,
        source_refs=["tool:search"],
    )
    await semantic.write_fact(
        content="checkout service times out calling the payment gateway",
        confidence=0.9,
        source_refs=["tool:search"],
    )
    results = await semantic.query("why does cartservice crash with a cache error", k=5)
    assert results
    assert "cache" in results[0].content
