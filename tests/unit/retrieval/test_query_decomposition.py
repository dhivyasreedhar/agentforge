from __future__ import annotations

import pytest
from qdrant_client import AsyncQdrantClient

from agentforge.retrieval.dense import DenseRetriever
from agentforge.retrieval.hybrid import HybridRetriever
from agentforge.retrieval.query_decomposition import QueryDecompositionRetriever, decompose_query
from agentforge.retrieval.sparse import SparseRetriever
from tests.fakes import FakeDenseEmbeddingProvider, FakeSparseEmbeddingProvider


def test_decompose_splits_on_and() -> None:
    sub_queries = decompose_query("What is sampling and how does propagation work")
    assert len(sub_queries) == 2
    assert "sampling" in sub_queries[0].lower()
    assert "propagation" in sub_queries[1].lower()


def test_decompose_splits_on_sentence_punctuation() -> None:
    sub_queries = decompose_query("What is sampling? How does propagation work?")
    assert len(sub_queries) == 2


def test_decompose_drops_fragments_too_short() -> None:
    sub_queries = decompose_query("What is X and Y")  # "Y" alone is too short a fragment
    # falls back to the whole query since no usable multi-word split exists
    assert sub_queries == ["What is X and Y"]


def test_decompose_falls_back_to_whole_query_when_no_split_found() -> None:
    assert decompose_query("a single simple question") == ["a single simple question"]


@pytest.mark.asyncio
async def test_decomposition_retriever_merges_results_from_sub_queries(
    populated_qdrant: AsyncQdrantClient,
) -> None:
    dense = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    sparse = SparseRetriever(client=populated_qdrant, embedder=FakeSparseEmbeddingProvider())
    hybrid = HybridRetriever(dense_retriever=dense, sparse_retriever=sparse)
    retriever = QueryDecompositionRetriever(base_retriever=hybrid)

    results = await retriever.retrieve("kubernetes pod namespace and docker trace sampling", 5)
    assert len(results) > 0
    assert all(r.strategy == "query_decomposition" for r in results)


@pytest.mark.asyncio
async def test_decomposition_on_empty_index_returns_nothing(
    empty_qdrant: AsyncQdrantClient,
) -> None:
    dense = DenseRetriever(client=empty_qdrant, embedder=FakeDenseEmbeddingProvider())
    sparse = SparseRetriever(client=empty_qdrant, embedder=FakeSparseEmbeddingProvider())
    hybrid = HybridRetriever(dense_retriever=dense, sparse_retriever=sparse)
    retriever = QueryDecompositionRetriever(base_retriever=hybrid)

    results = await retriever.retrieve("a and b", 5)
    assert results == []
