from __future__ import annotations

import pytest
from qdrant_client import AsyncQdrantClient

from agentforge.retrieval.dense import DenseRetriever
from agentforge.retrieval.filtered import FilteredRetriever, build_filter
from tests.fakes import FakeDenseEmbeddingProvider


def test_build_filter_with_no_criteria_returns_none() -> None:
    assert build_filter() is None


def test_build_filter_with_document_type_builds_a_filter() -> None:
    f = build_filter(document_type="markdown")
    assert f is not None


@pytest.mark.asyncio
async def test_filtered_retrieval_restricts_to_one_document_type(
    populated_qdrant: AsyncQdrantClient,
) -> None:
    dense = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    retriever = FilteredRetriever(base_retriever=dense)

    results = await retriever.retrieve("kubernetes pod docker sampling", 10, document_type="html")
    assert len(results) > 0
    assert all(r.document_type == "html" for r in results)
    assert all(r.strategy == "filtered" for r in results)


@pytest.mark.asyncio
async def test_filtered_retrieval_with_document_types_list(
    populated_qdrant: AsyncQdrantClient,
) -> None:
    dense = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    retriever = FilteredRetriever(base_retriever=dense)

    results = await retriever.retrieve(
        "kubernetes pod docker sampling", 10, document_types=["markdown", "html"]
    )
    assert len(results) > 0
    assert all(r.document_type in ("markdown", "html") for r in results)


@pytest.mark.asyncio
async def test_filter_excludes_the_other_document_type_entirely(
    populated_qdrant: AsyncQdrantClient,
) -> None:
    dense = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    retriever = FilteredRetriever(base_retriever=dense)

    markdown_only = await retriever.retrieve("sampling trace docker", 10, document_type="markdown")
    assert all(r.document_type == "markdown" for r in markdown_only)
    # the otel chunks (html) must not appear even though they're a strong
    # semantic match for this query
    assert all(not r.chunk_id.startswith("c-otel") for r in markdown_only)


@pytest.mark.asyncio
async def test_filtered_retrieval_on_empty_index_returns_nothing(
    empty_qdrant: AsyncQdrantClient,
) -> None:
    dense = DenseRetriever(client=empty_qdrant, embedder=FakeDenseEmbeddingProvider())
    retriever = FilteredRetriever(base_retriever=dense)
    results = await retriever.retrieve("anything", 5, document_type="markdown")
    assert results == []


@pytest.mark.asyncio
async def test_source_location_prefix_filters_client_side(
    populated_qdrant: AsyncQdrantClient,
) -> None:
    dense = DenseRetriever(client=populated_qdrant, embedder=FakeDenseEmbeddingProvider())
    retriever = FilteredRetriever(base_retriever=dense)

    results = await retriever.retrieve(
        "kubernetes pod", 10, source_location_prefix="file:///doc-k8s"
    )
    assert len(results) > 0
    assert all(r.source_location.startswith("file:///doc-k8s") for r in results)
