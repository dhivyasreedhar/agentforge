"""Dense vector retrieval: embed the query, search Qdrant's named dense vector."""

from __future__ import annotations

from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Filter, QueryResponse

from agentforge.core.models import RetrievalResult
from agentforge.ingestion.embedding.providers import DenseEmbeddingProvider
from agentforge.ingestion.embedding.qdrant_schema import COLLECTION_NAME, DENSE_VECTOR_NAME
from agentforge.retrieval.base import point_to_result, with_timeout
from agentforge.retrieval.config import RetrievalConfig


class DenseRetriever:
    def __init__(
        self,
        *,
        client: AsyncQdrantClient,
        embedder: DenseEmbeddingProvider,
        config: RetrievalConfig | None = None,
    ) -> None:
        self._client = client
        self._embedder = embedder
        self._config = config or RetrievalConfig()

    async def retrieve(
        self, query: str, k: int | None = None, *, query_filter: Filter | None = None
    ) -> list[RetrievalResult]:
        limit = k if k is not None else self._config.k
        query_vector = await self._embedder.embed_query(query)

        async def _search() -> QueryResponse:
            return await self._client.query_points(
                collection_name=COLLECTION_NAME,
                query=query_vector,
                using=DENSE_VECTOR_NAME,
                limit=limit,
                query_filter=query_filter,
            )

        response = await with_timeout(_search, timeout_seconds=self._config.timeout_seconds)
        points = response.points
        return [
            point_to_result(point, strategy="dense", retrieval_rank=rank, dense_score=point.score)
            for rank, point in enumerate(points)
        ]
