"""Real `PostgresMemoryStore` + real Qdrant-backed `EmbeddingIndex` round trip.
Requires `docker compose --profile infra up -d postgres qdrant` (Postgres host port
5434, Qdrant on 6333 — see docker-compose.yml). Skipped by default like every other
integration test (`pytest -m integration`).

Uses real `LocalDenseEmbeddingProvider` (no mocking of the embedding model) so
relevance ranking and tenant-filtered similarity search are genuinely exercised, not
just the plumbing around them.
"""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
from qdrant_client import AsyncQdrantClient

from agentforge.core.models import MemoryRecord
from agentforge.memory.embedding_index import EmbeddingIndex
from agentforge.memory.manager import MemoryManager
from agentforge.memory.qdrant_schema import ensure_collection_async
from agentforge.memory.store import PostgresMemoryStore

DSN = "postgresql://agentforge:agentforge@localhost:5434/agentforge"
QDRANT_URL = "http://localhost:6333"


def _qdrant_reachable() -> bool:
    try:
        response = httpx.get(f"{QDRANT_URL}/collections", timeout=2.0)
        return response.status_code == 200
    except httpx.HTTPError:
        return False


@pytest.fixture
def skip_unless_qdrant_reachable() -> None:
    if not _qdrant_reachable():
        pytest.skip("no Qdrant server reachable at localhost:6333")


@pytest.mark.integration
async def test_real_postgres_store_round_trips_a_record() -> None:
    store = PostgresMemoryStore(DSN)
    await store.connect()
    try:
        now = datetime.now(UTC)
        record = MemoryRecord(
            record_id="it-memory-1",
            kind="semantic",
            tenant_id="it-tenant",
            content="integration test fact",
            source_refs=["tool:search"],
            created_at=now,
            updated_at=now,
        )
        await store.write(record)
        loaded = await store.get("it-memory-1", tenant_id="it-tenant")
        assert loaded is not None
        assert loaded.content == "integration test fact"
        assert await store.get("it-memory-1", tenant_id="wrong-tenant") is None
    finally:
        await store.delete("it-memory-1", tenant_id="it-tenant")
        await store.aclose()


@pytest.mark.integration
async def test_real_semantic_memory_ranks_relevant_fact_above_unrelated_one(
    skip_unless_qdrant_reachable: None,
) -> None:
    postgres_store = PostgresMemoryStore(DSN)
    await postgres_store.connect()
    client = AsyncQdrantClient(url=QDRANT_URL)
    try:
        index = EmbeddingIndex(client=client)
        await ensure_collection_async(client, dense_dim=index.dense_dim)
        manager = MemoryManager(postgres_store, embedding_index=index)

        relevant = await manager.semantic.write_fact(
            content="cartservice throws a null pointer exception in AddItem",
            confidence=0.9,
            source_refs=["tool:search"],
            tenant_id="it-tenant",
        )
        unrelated = await manager.semantic.write_fact(
            content="the weather today is sunny with a light breeze",
            confidence=0.9,
            source_refs=["tool:search"],
            tenant_id="it-tenant",
        )

        results = await manager.semantic.query(
            "why does cartservice crash", tenant_id="it-tenant", k=5
        )

        assert results
        assert results[0].record_id == relevant.record_id

        other_tenant_results = await manager.semantic.query(
            "why does cartservice crash", tenant_id="other-tenant", k=5
        )
        assert other_tenant_results == []
    finally:
        await manager.delete(relevant.record_id, tenant_id="it-tenant")
        await manager.delete(unrelated.record_id, tenant_id="it-tenant")
        await client.close()
        await postgres_store.aclose()
