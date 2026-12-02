from __future__ import annotations

import pytest

from agentforge.core.errors import MemoryWriteRejectedError
from agentforge.memory.procedural import ProceduralMemory
from agentforge.memory.store import InMemoryMemoryStore
from agentforge.memory.write_policy import MemoryWritePolicy
from tests.unit.memory._fakes import FakeSimilarityIndex


def _memory() -> ProceduralMemory:
    return ProceduralMemory(
        InMemoryMemoryStore(),
        write_policy=MemoryWritePolicy(min_confidence=0.6),
        embedding_index=FakeSimilarityIndex(),
    )


async def test_write_workflow_rejects_a_non_done_task() -> None:
    procedural = _memory()
    with pytest.raises(MemoryWriteRejectedError, match="not 'done'"):
        await procedural.write_workflow(
            task_status="failed",
            goal="investigate cache error",
            description="checked cache config, then logs",
            steps=["check cache config", "check logs"],
            confidence=0.9,
            source_refs=["tool:search"],
        )


async def test_write_workflow_rejects_ungrounded_claim() -> None:
    procedural = _memory()
    with pytest.raises(MemoryWriteRejectedError):
        await procedural.write_workflow(
            task_status="done",
            goal="investigate cache error",
            description="checked cache config, then logs",
            steps=["check cache config"],
            confidence=0.9,
            source_refs=[],
        )


async def test_write_workflow_accepts_a_successful_grounded_task() -> None:
    procedural = _memory()
    record = await procedural.write_workflow(
        task_status="done",
        goal="investigate cache error",
        description="checked cache config, then checked logs for null pointer",
        steps=["check cache config", "check logs"],
        confidence=0.9,
        source_refs=["tool:search"],
    )
    assert record.kind == "procedural"
    assert record.metadata["steps"] == ["check cache config", "check logs"]


async def test_query_returns_similar_prior_workflow() -> None:
    procedural = _memory()
    await procedural.write_workflow(
        task_status="done",
        goal="cache error",
        description="checked cache config then checked logs for null pointer error",
        steps=["check cache config"],
        confidence=0.9,
        source_refs=["tool:search"],
    )
    results = await procedural.query("cache null pointer error investigation")
    assert len(results) == 1
