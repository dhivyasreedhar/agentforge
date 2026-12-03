from __future__ import annotations

import pytest

from agentforge.core.models import MemoryKind, MemoryRecord
from agentforge.integrations.otel_demo.similar_incidents import (
    build_retrieve_similar_incidents_tool,
)
from agentforge.memory.episodic import EpisodicMemory
from agentforge.memory.store import InMemoryMemoryStore


class _FakeIndex:
    def __init__(self) -> None:
        self._records: list[MemoryRecord] = []

    async def index(self, record: MemoryRecord) -> None:
        self._records.append(record)

    async def search(
        self, text: str, *, kind: MemoryKind, tenant_id: str | None, k: int
    ) -> list[tuple[str, float]]:
        return [(r.record_id, 1.0) for r in self._records if r.kind == kind][:k]

    async def delete(self, record_id: str) -> None:
        self._records = [r for r in self._records if r.record_id != record_id]


@pytest.mark.asyncio
async def test_retrieve_similar_incidents_returns_a_past_investigation() -> None:
    store = InMemoryMemoryStore()
    episodic = EpisodicMemory(store, embedding_index=_FakeIndex())
    await episodic.write_summary(
        task_id="t1",
        goal="investigate cart failures",
        summary="root cause was the cartFailure flag",
        status="done",
        source_refs=["tool:query_metrics"],
    )

    _, handler = build_retrieve_similar_incidents_tool(episodic)
    result = await handler({"goal": "cart is failing again"})

    assert len(result["incidents"]) == 1
    assert result["incidents"][0]["task_id"] == "t1"
    assert "cartFailure" in result["incidents"][0]["summary"]
