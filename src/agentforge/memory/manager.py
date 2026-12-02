"""`MemoryManager` — the one facade object a caller (CLI/SDK/agents integration)
holds: one `MemoryStore` + one `EmbeddingIndex` + one `MemoryWritePolicy`, shared by
all five kind-specific sub-APIs. Constructing one directly (rather than via
`factory.build_memory_manager`) is how every unit test wires an `InMemoryMemoryStore`
without touching Postgres/Qdrant.
"""

from __future__ import annotations

from agentforge.core.models import MemoryRecord
from agentforge.core.protocols import MemoryStore
from agentforge.memory.embedding_index import EMBEDDABLE_KINDS, EmbeddingIndex, SimilarityIndex
from agentforge.memory.episodic import EpisodicMemory
from agentforge.memory.procedural import ProceduralMemory
from agentforge.memory.semantic import SemanticMemory
from agentforge.memory.session import SessionMemory
from agentforge.memory.working import WorkingMemory
from agentforge.memory.write_policy import MemoryWritePolicy


class MemoryManager:
    def __init__(
        self,
        store: MemoryStore,
        *,
        embedding_index: SimilarityIndex | None = None,
        write_policy: MemoryWritePolicy | None = None,
    ) -> None:
        self.store = store
        self._index: SimilarityIndex = embedding_index or EmbeddingIndex()
        index = self._index
        policy = write_policy or MemoryWritePolicy()

        self.working = WorkingMemory(store)
        self.session = SessionMemory(store)
        self.episodic = EpisodicMemory(store, embedding_index=index)
        self.semantic = SemanticMemory(store, write_policy=policy, embedding_index=index)
        self.procedural = ProceduralMemory(store, write_policy=policy, embedding_index=index)

    async def write_episodic_summary(
        self,
        *,
        task_id: str,
        goal: str,
        summary: str,
        status: str,
        source_refs: list[str],
        tenant_id: str | None = None,
    ) -> MemoryRecord:
        """Satisfies `core.protocols.MemoryWriter` — the narrow surface `agents`
        depends on, so `agentforge.agents` never imports this module directly.
        """

        return await self.episodic.write_summary(
            task_id=task_id,
            goal=goal,
            summary=summary,
            status=status,
            source_refs=source_refs,
            tenant_id=tenant_id,
        )

    async def get(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None:
        return await self.store.get(record_id, tenant_id=tenant_id)

    async def delete(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None:
        """Deletes a record from the store **and**, for an embeddable kind, its
        vector from the similarity index — calling `self.store.delete()` directly
        would leave an orphaned Qdrant point behind (harmless since `query()` always
        re-checks the store and drops anything no longer there, but a real resource
        leak, found and fixed by live-testing the CLI's `delete` command against
        real Postgres+Qdrant).
        """

        record = await self.store.get(record_id, tenant_id=tenant_id)
        if record is None:
            return None
        await self.store.delete(record_id, tenant_id=tenant_id)
        if record.kind in EMBEDDABLE_KINDS:
            await self._index.delete(record_id)
        return record
