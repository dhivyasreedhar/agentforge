"""Session memory: conversation history, scoped by `session_id` (not `task_id` — a
session may span multiple agent task runs). Retrieved by exact scope and order, never
by similarity.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from agentforge.core.models import MemoryQuery, MemoryRecord
from agentforge.core.protocols import MemoryStore
from agentforge.memory.expiration import default_expires_at
from agentforge.memory.redaction import redact_metadata, redact_text


class SessionMemory:
    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    async def append_turn(
        self,
        *,
        session_id: str,
        role: str,
        content: str,
        task_id: str | None = None,
        tenant_id: str | None = None,
    ) -> MemoryRecord:
        now = datetime.now(UTC)
        record = MemoryRecord(
            record_id=str(uuid4()),
            kind="session",
            session_id=session_id,
            task_id=task_id,
            tenant_id=tenant_id,
            content=redact_text(content),
            metadata=redact_metadata({"role": role}),
            source_refs=[f"session:{session_id}"],
            created_at=now,
            updated_at=now,
            expires_at=default_expires_at("session", created_at=now),
        )
        await self._store.write(record)
        return record

    async def get_history(
        self, session_id: str, *, tenant_id: str | None = None, limit: int = 1000
    ) -> list[MemoryRecord]:
        turns = await self._store.query(
            MemoryQuery(kind="session", session_id=session_id, tenant_id=tenant_id, k=limit)
        )
        return sorted(turns, key=lambda r: r.created_at)
