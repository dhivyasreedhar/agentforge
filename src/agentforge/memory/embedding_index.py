"""Embeds `MemoryRecord.content` for similarity search, and queries it back. Only
three kinds ever get a vector — `semantic`/`episodic`/`procedural` — the kinds whose
whole point is "find something relevant to a new situation." `working`/`session`
records are retrieved by exact scope (`task_id`/`session_id`), never by similarity, so
they're never embedded or upserted here.

Reuses `agentforge.ingestion.embedding.providers.LocalDenseEmbeddingProvider` directly
— confirmed standalone (a `model_name`-only constructor, plain text-in/vector-out, no
ingestion-pipeline coupling) — the same category of generic-utility reuse
`agentforge.retrieval` already relies on for its tokenizer/embedding-cache imports.

Tenant isolation holds here too: a search always filters by the caller's `tenant_id`,
including the "no tenant set" case (`IsNullCondition`), so a similarity search never
crosses into another tenant's facts.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import (
    FieldCondition,
    Filter,
    IsNullCondition,
    MatchValue,
    PayloadField,
    PointStruct,
    ScoredPoint,
)

from agentforge.core.models import MemoryKind, MemoryRecord
from agentforge.ingestion.embedding.providers import (
    DenseEmbeddingProvider,
    LocalDenseEmbeddingProvider,
)
from agentforge.memory.qdrant_schema import COLLECTION_NAME, DENSE_VECTOR_NAME, point_id_for

EMBEDDABLE_KINDS: frozenset[MemoryKind] = frozenset({"semantic", "episodic", "procedural"})


@runtime_checkable
class SimilarityIndex(Protocol):
    """The structural shape `semantic.py`/`episodic.py`/`procedural.py`/`manager.py`
    actually depend on — real `EmbeddingIndex` satisfies this with no changes; unit
    tests pass a cheap deterministic fake instead of loading a real embedding model.
    """

    async def index(self, record: MemoryRecord) -> None: ...

    async def search(
        self, text: str, *, kind: MemoryKind | None, tenant_id: str | None, k: int
    ) -> list[tuple[str, float]]: ...

    async def delete(self, record_id: str) -> None: ...


class _EmptyQueryResponse:
    def __init__(self) -> None:
        self.points: list[ScoredPoint] = []


class _NoopQdrantClient:
    """Fallback used when no Qdrant connection is configured — similarity search
    degrades to "no similarity results" rather than raising, so `InMemoryMemoryStore`-
    only setups (unit tests, no-infra runs) still work; callers that actually need
    similarity ranking must configure Qdrant.
    """

    async def upsert(self, *, collection_name: str, points: list[PointStruct]) -> None:
        return None

    async def query_points(
        self,
        *,
        collection_name: str,
        query: list[float],
        using: str,
        query_filter: Filter,
        limit: int,
    ) -> _EmptyQueryResponse:
        return _EmptyQueryResponse()

    async def delete(self, *, collection_name: str, points_selector: list[str]) -> None:
        return None


def _tenant_filter(*, kind: MemoryKind | None, tenant_id: str | None) -> Filter:
    conditions: list[FieldCondition | IsNullCondition] = (
        [IsNullCondition(is_null=PayloadField(key="tenant_id"))]
        if tenant_id is None
        else [FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id))]
    )
    if kind is not None:
        conditions.append(FieldCondition(key="kind", match=MatchValue(value=kind)))
    return Filter(must=conditions)  # type: ignore[arg-type]


class EmbeddingIndex:
    def __init__(
        self,
        *,
        client: AsyncQdrantClient | _NoopQdrantClient | None = None,
        embedder: DenseEmbeddingProvider | None = None,
    ) -> None:
        self._client: AsyncQdrantClient | _NoopQdrantClient = client or _NoopQdrantClient()
        self._embedder: DenseEmbeddingProvider = embedder or LocalDenseEmbeddingProvider()

    @property
    def dense_dim(self) -> int:
        return self._embedder.dimensions

    async def index(self, record: MemoryRecord) -> None:
        if record.kind not in EMBEDDABLE_KINDS:
            return
        [vector] = await self._embedder.embed_documents([record.content])
        await self._client.upsert(
            collection_name=COLLECTION_NAME,
            points=[
                PointStruct(
                    id=point_id_for(record.record_id),
                    vector={DENSE_VECTOR_NAME: vector},
                    payload={
                        "record_id": record.record_id,
                        "kind": record.kind,
                        "tenant_id": record.tenant_id,
                    },
                )
            ],
        )

    async def search(
        self, text: str, *, kind: MemoryKind | None, tenant_id: str | None, k: int
    ) -> list[tuple[str, float]]:
        """Returns `(record_id, similarity_score)` pairs, highest similarity first."""

        vector = await self._embedder.embed_query(text)
        response = await self._client.query_points(
            collection_name=COLLECTION_NAME,
            query=vector,
            using=DENSE_VECTOR_NAME,
            query_filter=_tenant_filter(kind=kind, tenant_id=tenant_id),
            limit=k,
        )
        points = response.points
        return [(str(hit.payload["record_id"]), hit.score) for hit in points if hit.payload]

    async def delete(self, record_id: str) -> None:
        await self._client.delete(
            collection_name=COLLECTION_NAME, points_selector=[point_id_for(record_id)]
        )
