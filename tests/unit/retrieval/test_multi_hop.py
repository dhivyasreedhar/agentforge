from __future__ import annotations

import pytest
from qdrant_client import AsyncQdrantClient

from agentforge.core.models import RetrievalResult
from agentforge.retrieval.config import RetrievalConfig
from agentforge.retrieval.dense import DenseRetriever
from agentforge.retrieval.hybrid import HybridRetriever
from agentforge.retrieval.multi_hop import MultiHopRetriever, extract_follow_up_terms
from agentforge.retrieval.sparse import SparseRetriever
from tests.fakes import FakeDenseEmbeddingProvider, FakeSparseEmbeddingProvider


def _result(content: str) -> RetrievalResult:
    return RetrievalResult(
        chunk_id="c",
        document_id="d",
        content=content,
        source_location="file:///x",
        document_type="text",
        retrieval_rank=0,
        strategy="dense",
    )


def test_extract_follow_up_terms_finds_capitalized_and_snake_case_terms() -> None:
    results = [_result("The CartService calls payment_gateway for checkout.")]
    terms = extract_follow_up_terms(results, query="checkout", n=5)
    assert "CartService" in terms
    assert "payment_gateway" in terms


def test_extract_follow_up_terms_excludes_words_already_in_query() -> None:
    results = [_result("CartService handles Checkout.")]
    terms = extract_follow_up_terms(results, query="checkout flow", n=5)
    assert "Checkout" not in terms  # already in the query (case-insensitive)
    assert "CartService" in terms


def test_extract_follow_up_terms_respects_n_limit() -> None:
    results = [_result("Alpha Beta Gamma Delta Epsilon")]
    terms = extract_follow_up_terms(results, query="", n=2)
    assert len(terms) <= 2


def test_extract_follow_up_terms_empty_results_returns_nothing() -> None:
    assert extract_follow_up_terms([], query="anything", n=5) == []


@pytest.mark.asyncio
async def test_multi_hop_is_bounded_by_max_hops(populated_qdrant: AsyncQdrantClient) -> None:
    dense = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    sparse = SparseRetriever(client=populated_qdrant, embedder=FakeSparseEmbeddingProvider())
    hybrid = HybridRetriever(dense_retriever=dense, sparse_retriever=sparse)
    retriever = MultiHopRetriever(base_retriever=hybrid, config=RetrievalConfig(max_hops=2))

    results = await retriever.retrieve("kubernetes pod", 5)
    assert all(r.hop < 2 for r in results)


@pytest.mark.asyncio
async def test_multi_hop_on_empty_index_returns_nothing(empty_qdrant: AsyncQdrantClient) -> None:
    dense = DenseRetriever(client=empty_qdrant, embedder=FakeDenseEmbeddingProvider())
    sparse = SparseRetriever(client=empty_qdrant, embedder=FakeSparseEmbeddingProvider())
    hybrid = HybridRetriever(dense_retriever=dense, sparse_retriever=sparse)
    retriever = MultiHopRetriever(base_retriever=hybrid)

    results = await retriever.retrieve("anything", 5)
    assert results == []


@pytest.mark.asyncio
async def test_multi_hop_results_are_tagged_with_their_strategy(
    populated_qdrant: AsyncQdrantClient,
) -> None:
    dense = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    sparse = SparseRetriever(client=populated_qdrant, embedder=FakeSparseEmbeddingProvider())
    hybrid = HybridRetriever(dense_retriever=dense, sparse_retriever=sparse)
    retriever = MultiHopRetriever(base_retriever=hybrid)

    results = await retriever.retrieve("kubernetes pod namespace", 5)
    assert all(r.strategy == "multi_hop" for r in results)
