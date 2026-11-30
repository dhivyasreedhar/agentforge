from __future__ import annotations

import pytest
from qdrant_client import AsyncQdrantClient

from agentforge.retrieval.sparse import SparseRetriever
from tests.fakes import FakeSparseEmbeddingProvider


@pytest.mark.asyncio
async def test_empty_index_returns_no_results(empty_qdrant: AsyncQdrantClient) -> None:
    retriever = SparseRetriever(client=empty_qdrant, embedder=FakeSparseEmbeddingProvider())
    results = await retriever.retrieve("kubernetes pod", 5)
    assert results == []


@pytest.mark.asyncio
async def test_retrieves_by_keyword_overlap(populated_qdrant: AsyncQdrantClient) -> None:
    retriever = SparseRetriever(client=populated_qdrant, embedder=FakeSparseEmbeddingProvider())
    results = await retriever.retrieve("docker sampling trace", 5)

    assert len(results) > 0
    assert results[0].strategy == "sparse"
    assert results[0].sparse_score is not None
    assert results[0].chunk_id.startswith("c-otel")  # otel chunks mention these terms


@pytest.mark.asyncio
async def test_irrelevant_query_does_not_crash(populated_qdrant: AsyncQdrantClient) -> None:
    retriever = SparseRetriever(client=populated_qdrant, embedder=FakeSparseEmbeddingProvider())
    results = await retriever.retrieve("zzz nonexistent keyword blah", 5)
    assert isinstance(results, list)
