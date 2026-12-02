"""Composition root for `agentforge.memory`: wires a real `MemoryManager` from
`Settings`, mirroring `agents/sdk.py`'s `build_dependencies` — the one place this
package imports concrete infra clients (`asyncpg`, `qdrant_client`) rather than
operating purely against `core.protocols`.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from qdrant_client import AsyncQdrantClient

from agentforge.core.config import Settings, get_settings
from agentforge.core.protocols import MemoryStore
from agentforge.memory.embedding_index import EmbeddingIndex
from agentforge.memory.manager import MemoryManager
from agentforge.memory.qdrant_schema import ensure_collection_async
from agentforge.memory.store import InMemoryMemoryStore, PostgresMemoryStore
from agentforge.memory.write_policy import MemoryWritePolicy


@asynccontextmanager
async def build_memory_manager(
    settings: Settings | None = None, *, min_confidence: float = 0.6
) -> AsyncIterator[MemoryManager]:
    """`PostgresMemoryStore` + real Qdrant-backed `EmbeddingIndex` when both
    `database_url` and `qdrant_url` are configured; otherwise an
    `InMemoryMemoryStore` with a no-op embedding index (similarity queries return no
    results — stated plainly in `embedding_index._NoopQdrantClient`'s docstring).
    """

    settings = settings or get_settings()
    postgres_store: PostgresMemoryStore | None = None
    qdrant_client: AsyncQdrantClient | None = None
    try:
        embedding_index = EmbeddingIndex()
        if settings.qdrant_url is not None:
            qdrant_client = AsyncQdrantClient(url=str(settings.qdrant_url))
            embedding_index = EmbeddingIndex(client=qdrant_client)
            await ensure_collection_async(qdrant_client, dense_dim=embedding_index.dense_dim)

        store: MemoryStore
        if settings.database_url is not None:
            postgres_store = PostgresMemoryStore(str(settings.database_url))
            await postgres_store.connect()
            store = postgres_store
        else:
            store = InMemoryMemoryStore()

        yield MemoryManager(
            store,
            embedding_index=embedding_index,
            write_policy=MemoryWritePolicy(min_confidence=min_confidence),
        )
    finally:
        if postgres_store is not None:
            await postgres_store.aclose()
        if qdrant_client is not None:
            await qdrant_client.close()
