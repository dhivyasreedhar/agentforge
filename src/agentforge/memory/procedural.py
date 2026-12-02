"""Procedural memory: reusable successful workflows. A workflow is only ever written
for a task that completed with `status="done"` and real evidence — this module
enforces that at the call boundary rather than trusting the caller, since a failed or
inconclusive run's "workflow" is exactly the kind of thing that must not be reinforced
as a successful pattern. Goes through `MemoryWritePolicy` like semantic facts (same
`source_refs`/confidence gate), but has no contradiction logic — multiple workflows
for similar goals are allowed to coexist (a `Planner` deciding which one is relevant
is `query()`'s job, not this module's).

Retrieval is a **hint**, never auto-applied: `query()` returns similar past workflows
for a `Planner` to optionally reference; nothing in this module feeds them back into
a plan automatically.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from agentforge.core.errors import MemoryWriteRejectedError
from agentforge.core.models import MemoryRecord
from agentforge.core.protocols import MemoryStore
from agentforge.memory.embedding_index import SimilarityIndex
from agentforge.memory.redaction import redact_metadata
from agentforge.memory.write_policy import MemoryWritePolicy


class ProceduralMemory:
    def __init__(
        self,
        store: MemoryStore,
        *,
        write_policy: MemoryWritePolicy,
        embedding_index: SimilarityIndex,
    ) -> None:
        self._store = store
        self._write_policy = write_policy
        self._index = embedding_index

    async def write_workflow(
        self,
        *,
        task_status: str,
        goal: str,
        description: str,
        steps: list[str],
        confidence: float,
        source_refs: list[str],
        tenant_id: str | None = None,
    ) -> MemoryRecord:
        if task_status != "done":
            raise MemoryWriteRejectedError(
                f"rejected procedural write: task_status {task_status!r} is not "
                "'done' — only a successfully completed task's workflow may be "
                "reinforced as a reusable pattern"
            )
        now = datetime.now(UTC)
        record = MemoryRecord(
            record_id=str(uuid4()),
            kind="procedural",
            tenant_id=tenant_id,
            content=description,
            metadata=redact_metadata({"goal": goal, "steps": steps}),
            confidence=confidence,
            source_refs=source_refs,
            created_at=now,
            updated_at=now,
        )
        self._write_policy.validate(record)
        await self._store.write(record)
        await self._index.index(record)
        return record

    async def query(
        self, goal: str, *, tenant_id: str | None = None, k: int = 5
    ) -> list[MemoryRecord]:
        hits = await self._index.search(goal, kind="procedural", tenant_id=tenant_id, k=k)
        records = []
        for record_id, _score in hits:
            record = await self._store.get(record_id, tenant_id=tenant_id)
            if record is not None and record.status == "active":
                records.append(record)
        return records
