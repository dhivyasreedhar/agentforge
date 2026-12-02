"""Episodic memory: distilled summaries of completed investigations, written once a
task reaches a terminal status. Queryable both by exact `task_id` and by similarity
to a new goal ("find a relevant past investigation") — one of the three kinds
`embedding_index` actually embeds.

Writing an episodic summary doesn't go through `write_policy` — it records what a
task's own real run produced (its `ExecutionResult`), not an asserted claim about the
world.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from agentforge.core.models import MemoryQuery, MemoryRecord
from agentforge.core.protocols import MemoryStore
from agentforge.memory.embedding_index import SimilarityIndex


class EpisodicMemory:
    def __init__(
        self, store: MemoryStore, *, embedding_index: SimilarityIndex | None = None
    ) -> None:
        self._store = store
        self._index = embedding_index

    async def write_summary(
        self,
        *,
        task_id: str,
        goal: str,
        summary: str,
        status: str,
        source_refs: list[str],
        tenant_id: str | None = None,
    ) -> MemoryRecord:
        now = datetime.now(UTC)
        record = MemoryRecord(
            record_id=str(uuid4()),
            kind="episodic",
            task_id=task_id,
            tenant_id=tenant_id,
            content=summary,
            metadata={"goal": goal, "status": status},
            source_refs=source_refs,
            created_at=now,
            updated_at=now,
        )
        await self._store.write(record)
        if self._index is not None:
            await self._index.index(record)
        return record

    async def get_for_task(
        self, task_id: str, *, tenant_id: str | None = None
    ) -> list[MemoryRecord]:
        return await self._store.query(
            MemoryQuery(kind="episodic", task_id=task_id, tenant_id=tenant_id, k=100)
        )

    async def query_similar(
        self, goal: str, *, tenant_id: str | None = None, k: int = 5
    ) -> list[MemoryRecord]:
        if self._index is None:
            return []
        hits = await self._index.search(goal, kind="episodic", tenant_id=tenant_id, k=k)
        records = []
        for record_id, _score in hits:
            record = await self._store.get(record_id, tenant_id=tenant_id)
            if record is not None:
                records.append(record)
        return records
