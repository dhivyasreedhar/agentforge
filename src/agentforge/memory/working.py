"""Working memory: active task state and tool results — the one kind with the
shortest useful lifetime (`expiration.DEFAULT_TTL_SECONDS["working"]`). Scoped
strictly by `task_id`; never retrieved by similarity (see `embedding_index.
EMBEDDABLE_KINDS` — `working` is deliberately excluded).
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from agentforge.core.models import MemoryQuery, MemoryRecord
from agentforge.core.protocols import MemoryStore
from agentforge.memory.expiration import default_expires_at
from agentforge.memory.redaction import redact_metadata, redact_text


class WorkingMemory:
    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    async def put(
        self,
        *,
        task_id: str,
        key: str,
        value: str,
        metadata: dict[str, object] | None = None,
        source_refs: list[str] | None = None,
        tenant_id: str | None = None,
    ) -> MemoryRecord:
        now = datetime.now(UTC)
        record = MemoryRecord(
            record_id=str(uuid4()),
            kind="working",
            task_id=task_id,
            tenant_id=tenant_id,
            content=redact_text(value),
            metadata=redact_metadata({"key": key, **(metadata or {})}),
            source_refs=source_refs or [],
            created_at=now,
            updated_at=now,
            expires_at=default_expires_at("working", created_at=now),
        )
        await self._store.write(record)
        return record

    async def get_task_state(
        self, task_id: str, *, tenant_id: str | None = None
    ) -> list[MemoryRecord]:
        return await self._store.query(
            MemoryQuery(kind="working", task_id=task_id, tenant_id=tenant_id, k=1000)
        )

    async def clear(self, task_id: str, *, tenant_id: str | None = None) -> None:
        for record in await self.get_task_state(task_id, tenant_id=tenant_id):
            await self._store.delete(record.record_id, tenant_id=tenant_id)
