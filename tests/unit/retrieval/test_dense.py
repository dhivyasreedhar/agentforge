from __future__ import annotations

import pytest
from qdrant_client import AsyncQdrantClient

from agentforge.retrieval.dense import DenseRetriever
from tests.fakes import FakeDenseEmbeddingProvider


@pytest.mark.asyncio
async def test_empty_index_returns_no_results(empty_qdrant: AsyncQdrantClient) -> None:
    retriever = DenseRetriever(client=empty_qdrant, embedder=FakeDenseEmbeddingProvider())
    results = await retriever.retrieve("kubernetes pod", 5)
    assert results == []


@pytest.mark.asyncio
async def test_retrieves_and_ranks_by_dense_similarity(populated_qdrant: AsyncQdrantClient) -> None:
    retriever = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    results = await retriever.retrieve("kubernetes pod namespace", 5)

    assert len(results) > 0
    assert results[0].strategy == "dense"
    assert results[0].dense_score is not None
    # the fixture's k8s chunks mention pod/namespace most; should rank first
    assert results[0].chunk_id.startswith("c-k8s")


@pytest.mark.asyncio
async def test_result_contains_full_provenance(populated_qdrant: AsyncQdrantClient) -> None:
    retriever = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    [first, *_rest] = await retriever.retrieve("kubernetes pod", 1)

    assert first.document_id
    assert first.source_location
    assert first.heading_context == ["Fixture Section"]
    assert first.source_revision == "abc123"
    assert first.retrieval_rank == 0


@pytest.mark.asyncio
async def test_irrelevant_query_still_returns_results_without_crashing(
    populated_qdrant: AsyncQdrantClient,
) -> None:
    """A query with no real relationship to the indexed content must not
    crash or raise — dense search always returns its nearest neighbors by
    cosine distance, even if none are a good match.
    """

    retriever = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    results = await retriever.retrieve("completely unrelated nonsense query", 5)
    assert isinstance(results, list)  # doesn't raise; may be non-empty with low scores


@pytest.mark.asyncio
async def test_k_limits_result_count(populated_qdrant: AsyncQdrantClient) -> None:
    retriever = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    results = await retriever.retrieve("kubernetes pod", 2)
    assert len(results) <= 2
