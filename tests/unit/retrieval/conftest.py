"""Shared fixtures for retrieval unit tests: a real embedded-local Qdrant
client (on-disk, no server, no network) pre-populated with a small, known set
of indexed chunks via the fake embedders, so retrieval strategy tests exercise
the real Qdrant query path without depending on real models or a server.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from qdrant_client import AsyncQdrantClient, QdrantClient

from agentforge.core.models import Chunk, ChunkMetadata
from agentforge.ingestion.embedding.cache import EmbeddingCache
from agentforge.ingestion.embedding.indexer import Indexer
from tests.fakes import FakeDenseEmbeddingProvider, FakeSparseEmbeddingProvider

_FIXTURE_CHUNKS: list[tuple[str, str, str]] = [
    # (chunk_id, document_id, content) — content deliberately uses the fake
    # embedders' fixed vocabulary (python/error/kubernetes/pod/database/
    # timeout/sampling/trace/docker/namespace) so dense/sparse scoring is
    # meaningfully different across documents, not random.
    ("c-k8s-pod", "doc-k8s", "Kubernetes pod scheduling and namespace isolation."),
    ("c-k8s-timeout", "doc-k8s", "Kubernetes namespace pod database timeout troubleshooting."),
    ("c-py-error", "doc-py", "Python error handling and database connection timeout."),
    ("c-otel-trace", "doc-otel", "OpenTelemetry trace sampling and docker deployment."),
    ("c-otel-sampling", "doc-otel", "Sampling configuration for trace collection in docker."),
]


def _fixture_chunk(chunk_id: str, document_id: str, content: str, document_type: str) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        metadata=ChunkMetadata(
            parent_document_id=document_id,
            source_location=f"file:///{document_id}.md#L1-L1",
            source_revision="abc123",
            heading_context=["Fixture Section"],
            token_count=len(content.split()),
            chunk_index=0,
            content_hash=f"hash-{chunk_id}",
            strategy="heading_aware",
            document_type=document_type,  # type: ignore[arg-type]
        ),
        content=content,
    )


@pytest_asyncio.fixture
async def populated_qdrant(tmp_path: Path) -> AsyncIterator[AsyncQdrantClient]:
    """An embedded-local Qdrant store, indexed with `_FIXTURE_CHUNKS` (3 of
    them tagged document_type='markdown', 2 tagged 'html', for the metadata-
    filter tests) via the real `Indexer` + fake embedders.
    """

    qdrant_path = str(tmp_path / "qdrant")
    sync_client = QdrantClient(path=qdrant_path)
    cache = EmbeddingCache(tmp_path / "cache.db")
    indexer = Indexer(
        client=sync_client,
        dense_provider=FakeDenseEmbeddingProvider(),
        sparse_provider=FakeSparseEmbeddingProvider(),
        cache=cache,
        index_dir=tmp_path / "index",
    )
    doc_types = {"doc-k8s": "markdown", "doc-py": "markdown", "doc-otel": "html"}
    chunks = [
        (_fixture_chunk(cid, did, content, doc_types[did]), "heading_aware")
        for cid, did, content in _FIXTURE_CHUNKS
    ]
    report = await indexer.index(chunks)
    assert report.errors == []
    sync_client.close()
    cache.close()

    async_client = AsyncQdrantClient(path=qdrant_path)
    try:
        yield async_client
    finally:
        await async_client.close()


@pytest_asyncio.fixture
async def empty_qdrant(tmp_path: Path) -> AsyncIterator[AsyncQdrantClient]:
    """A Qdrant store with the collection created but zero points — for the
    'empty index' test requirement.
    """

    from agentforge.ingestion.embedding.qdrant_schema import ensure_collection_async

    qdrant_path = str(tmp_path / "qdrant_empty")
    client = AsyncQdrantClient(path=qdrant_path)
    await ensure_collection_async(client, dense_dim=FakeDenseEmbeddingProvider.dimensions)
    try:
        yield client
    finally:
        await client.close()


@pytest.fixture
def dense_embedder() -> FakeDenseEmbeddingProvider:
    return FakeDenseEmbeddingProvider()


@pytest.fixture
def sparse_embedder() -> FakeSparseEmbeddingProvider:
    return FakeSparseEmbeddingProvider()
