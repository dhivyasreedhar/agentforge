"""Semantic memory: validated, persistent facts. Every write is gated by
`MemoryWritePolicy` (no ungrounded model assertion is ever promoted to a fact) and
checked against existing active facts for the same tenant:

- An exact content match (same `scoring.content_hash`) is a no-op dedup — the
  existing record is returned unchanged rather than writing a duplicate.
- A near-duplicate-but-different match (similarity above `contradiction_threshold`
  but text differs) is treated as a **contradiction**: the existing record is marked
  `superseded` (never deleted — its history stays inspectable), and the new record is
  written with `supersedes_record_id` pointing at it and `version` incremented.
- Otherwise it's a genuinely new fact (`version=1`).

`query()` ranks by `scoring.combined_score` (relevance + recency), filters expired
records, and excludes anything already `superseded`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from agentforge.core.models import MemoryRecord
from agentforge.core.protocols import MemoryStore
from agentforge.memory.embedding_index import SimilarityIndex
from agentforge.memory.expiration import is_expired
from agentforge.memory.redaction import redact_metadata, redact_text
from agentforge.memory.scoring import combined_score, content_hash, recency_score
from agentforge.memory.write_policy import MemoryWritePolicy

_CONTRADICTION_SIMILARITY_THRESHOLD = 0.85


class SemanticMemory:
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

    async def write_fact(
        self,
        *,
        content: str,
        confidence: float,
        source_refs: list[str],
        task_id: str | None = None,
        tenant_id: str | None = None,
        metadata: dict[str, object] | None = None,
    ) -> MemoryRecord:
        now = datetime.now(UTC)
        redacted_content = redact_text(content)
        candidate = MemoryRecord(
            record_id=str(uuid4()),
            kind="semantic",
            task_id=task_id,
            tenant_id=tenant_id,
            content=redacted_content,
            metadata=redact_metadata(metadata or {}),
            confidence=confidence,
            source_refs=source_refs,
            created_at=now,
            updated_at=now,
        )
        self._write_policy.validate(candidate)

        existing = await self._find_closest_active(redacted_content, tenant_id=tenant_id)
        if existing is not None:
            existing_record, similarity = existing
            if content_hash(existing_record.content) == content_hash(redacted_content):
                return existing_record
            if similarity >= _CONTRADICTION_SIMILARITY_THRESHOLD:
                superseded = existing_record.model_copy(
                    update={"status": "superseded", "updated_at": now}
                )
                await self._store.write(superseded)
                candidate = candidate.model_copy(
                    update={
                        "supersedes_record_id": existing_record.record_id,
                        "version": existing_record.version + 1,
                    }
                )

        await self._store.write(candidate)
        await self._index.index(candidate)
        return candidate

    async def query(
        self, query_text: str, *, tenant_id: str | None = None, k: int = 10
    ) -> list[MemoryRecord]:
        now = datetime.now(UTC)
        hits = await self._index.search(query_text, kind="semantic", tenant_id=tenant_id, k=k * 3)
        scored: list[tuple[float, MemoryRecord]] = []
        for record_id, relevance in hits:
            record = await self._store.get(record_id, tenant_id=tenant_id)
            if record is None or record.status != "active" or is_expired(record, now=now):
                continue
            score = combined_score(relevance=relevance, recency=_recency(record, now))
            scored.append((score, record))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [record for _score, record in scored[:k]]

    async def _find_closest_active(
        self, content: str, *, tenant_id: str | None
    ) -> tuple[MemoryRecord, float] | None:
        hits = await self._index.search(content, kind="semantic", tenant_id=tenant_id, k=1)
        if not hits:
            return None
        record_id, similarity = hits[0]
        record = await self._store.get(record_id, tenant_id=tenant_id)
        if record is None or record.status != "active":
            return None
        return record, similarity


def _recency(record: MemoryRecord, now: datetime) -> float:
    return recency_score(record.updated_at, now=now)
