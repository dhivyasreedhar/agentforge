from __future__ import annotations

import pytest
from qdrant_client import AsyncQdrantClient

from agentforge.retrieval.dense import DenseRetriever
from agentforge.retrieval.hybrid import HybridRetriever
from agentforge.retrieval.reranking import CrossEncoderRerankingRetriever
from agentforge.retrieval.sparse import SparseRetriever
from tests.fakes import (
    FakeCrossEncoderReranker,
    FakeDenseEmbeddingProvider,
    FakeSparseEmbeddingProvider,
)


@pytest.mark.asyncio
async def test_reranking_reorders_by_cross_encoder_score(
    populated_qdrant: AsyncQdrantClient,
) -> None:
    dense = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    sparse = SparseRetriever(client=populated_qdrant, embedder=FakeSparseEmbeddingProvider())
    hybrid = HybridRetriever(dense_retriever=dense, sparse_retriever=sparse)
    reranker = CrossEncoderRerankingRetriever(
        base_retriever=hybrid, reranker=FakeCrossEncoderReranker()
    )

    results = await reranker.retrieve("kubernetes pod namespace", 3)
    assert len(results) > 0
    assert all(r.rerank_score is not None for r in results)
    assert all(r.strategy == "reranked" for r in results)
    # scores must be in descending order
    scores = [r.rerank_score for r in results]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.asyncio
async def test_reranking_on_empty_index_returns_nothing(empty_qdrant: AsyncQdrantClient) -> None:
    dense = DenseRetriever(client=empty_qdrant, embedder=FakeDenseEmbeddingProvider())
    sparse = SparseRetriever(client=empty_qdrant, embedder=FakeSparseEmbeddingProvider())
    hybrid = HybridRetriever(dense_retriever=dense, sparse_retriever=sparse)
    reranker = CrossEncoderRerankingRetriever(
        base_retriever=hybrid, reranker=FakeCrossEncoderReranker()
    )

    results = await reranker.retrieve("anything", 5)
    assert results == []


@pytest.mark.asyncio
async def test_reranking_respects_k(populated_qdrant: AsyncQdrantClient) -> None:
    dense = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    sparse = SparseRetriever(client=populated_qdrant, embedder=FakeSparseEmbeddingProvider())
    hybrid = HybridRetriever(dense_retriever=dense, sparse_retriever=sparse)
    reranker = CrossEncoderRerankingRetriever(
        base_retriever=hybrid, reranker=FakeCrossEncoderReranker()
    )

    results = await reranker.retrieve("kubernetes pod", 1)
    assert len(results) <= 1
