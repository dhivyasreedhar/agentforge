"""Indexer tests against a real embedded-local Qdrant (on-disk, no server, no
network) and the fake embedders from tests/fakes.py. Covers: empty input,
incremental re-indexing, duplicate content across chunks, and the fresh-
Qdrant-store-with-stale-manifest scenario that was a real bug found while
testing this phase (see indexer.py's module docstring).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from agentforge.core.models import Chunk, ChunkMetadata
from agentforge.ingestion.embedding.cache import EmbeddingCache
from agentforge.ingestion.embedding.indexer import Indexer
from agentforge.ingestion.embedding.qdrant_schema import COLLECTION_NAME, ensure_collection
from tests.fakes import FakeDenseEmbeddingProvider, FakeSparseEmbeddingProvider


def _chunk(chunk_id: str, content: str, content_hash: str, document_id: str = "d1") -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        metadata=ChunkMetadata(
            parent_document_id=document_id,
            source_location=f"file:///{document_id}#L1-L1",
            token_count=5,
            chunk_index=0,
            content_hash=content_hash,
            strategy="heading_aware",
            document_type="markdown",
        ),
        content=content,
    )


@pytest.fixture
def indexer(tmp_path: Path) -> tuple[Indexer, QdrantClient, EmbeddingCache]:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    cache = EmbeddingCache(tmp_path / "cache.db")
    idx = Indexer(
        client=client,
        dense_provider=FakeDenseEmbeddingProvider(),
        sparse_provider=FakeSparseEmbeddingProvider(),
        cache=cache,
        index_dir=tmp_path / "index",
    )
    return idx, client, cache


@pytest.mark.asyncio
async def test_indexing_empty_chunk_list_does_nothing(
    indexer: tuple[Indexer, QdrantClient, EmbeddingCache],
) -> None:
    idx, client, _cache = indexer
    report = await idx.index([])
    assert report.chunks_discovered == 0
    assert report.chunks_upserted == 0
    assert report.errors == []
    # the collection still gets created even with no points, since
    # ensure_collection runs unconditionally
    assert client.collection_exists(COLLECTION_NAME)


@pytest.mark.asyncio
async def test_basic_indexing_upserts_every_chunk(
    indexer: tuple[Indexer, QdrantClient, EmbeddingCache],
) -> None:
    idx, client, _cache = indexer
    chunks = [
        (_chunk("c1", "kubernetes pod error", "h1"), "heading_aware"),
        (_chunk("c2", "python database timeout", "h2"), "heading_aware"),
    ]
    report = await idx.index(chunks)
    assert report.chunks_discovered == 2
    assert report.chunks_upserted == 2
    assert report.embedding_cache_misses == 2
    assert report.embedding_cache_hits == 0

    info = client.get_collection(COLLECTION_NAME)
    assert info.points_count == 2


@pytest.mark.asyncio
async def test_duplicate_content_across_chunks_each_gets_its_own_point(
    indexer: tuple[Indexer, QdrantClient, EmbeddingCache],
) -> None:
    """Two different chunks (different ids, different documents) with
    byte-identical content: both must still be independently retrievable, and
    the second one's embedding comes from the cache rather than a second
    real embed call.
    """

    idx, client, _cache = indexer
    chunks = [
        (_chunk("c1", "duplicate content here", "same-hash", document_id="d1"), "heading_aware"),
        (_chunk("c2", "duplicate content here", "same-hash", document_id="d2"), "heading_aware"),
    ]
    report = await idx.index(chunks)

    assert report.chunks_upserted == 2
    assert report.embedding_cache_misses == 1  # only the first was a real embed call
    assert report.embedding_cache_hits == 1  # the second hit the cache

    info = client.get_collection(COLLECTION_NAME)
    assert info.points_count == 2  # both duplicate-content chunks are separately indexed


@pytest.mark.asyncio
async def test_second_run_with_unchanged_content_uses_cache_not_fresh_embedding(
    indexer: tuple[Indexer, QdrantClient, EmbeddingCache],
) -> None:
    idx, _client, _cache = indexer
    chunks = [(_chunk("c1", "some content", "h1"), "heading_aware")]
    await idx.index(chunks)

    second_report = await idx.index(chunks)
    assert second_report.embedding_cache_misses == 0
    assert second_report.embedding_cache_hits == 1
    assert second_report.chunks_skipped_unchanged == 1
    assert second_report.chunks_upserted == 1  # still upserted — see module docstring


@pytest.mark.asyncio
async def test_indexing_into_a_fresh_qdrant_store_with_a_stale_manifest_still_upserts(
    tmp_path: Path,
) -> None:
    """Regression test for the real bug found during this phase: reusing an
    on-disk manifest/cache against a *different* (freshly created) Qdrant
    store must not silently skip upserting chunks the manifest considers
    'unchanged' — see indexer.py's module docstring.
    """

    cache = EmbeddingCache(tmp_path / "cache.db")
    index_dir = tmp_path / "index"
    chunks = [(_chunk("c1", "some content", "h1"), "heading_aware")]

    first_client = QdrantClient(path=str(tmp_path / "qdrant_store_one"))
    first_indexer = Indexer(
        client=first_client,
        dense_provider=FakeDenseEmbeddingProvider(),
        sparse_provider=FakeSparseEmbeddingProvider(),
        cache=cache,
        index_dir=index_dir,
    )
    await first_indexer.index(chunks)
    first_client.close()

    # same cache + manifest, but a brand new, empty Qdrant store
    second_client = QdrantClient(path=str(tmp_path / "qdrant_store_two"))
    second_indexer = Indexer(
        client=second_client,
        dense_provider=FakeDenseEmbeddingProvider(),
        sparse_provider=FakeSparseEmbeddingProvider(),
        cache=cache,
        index_dir=index_dir,
    )
    report = await second_indexer.index(chunks)

    assert report.chunks_skipped_unchanged == 1  # the manifest did consider it unchanged
    assert report.chunks_upserted == 1  # but it was still upserted into the new store
    info = second_client.get_collection(COLLECTION_NAME)
    assert info.points_count == 1  # the fix: the new store actually has the point
    second_client.close()


@pytest.mark.asyncio
async def test_version_mismatch_is_surfaced_as_an_error_not_silently_ignored(
    tmp_path: Path,
) -> None:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    cache = EmbeddingCache(tmp_path / "cache.db")
    index_dir = tmp_path / "index"
    chunks = [(_chunk("c1", "some content", "h1"), "heading_aware")]

    first = Indexer(
        client=client,
        dense_provider=FakeDenseEmbeddingProvider(),
        sparse_provider=FakeSparseEmbeddingProvider(),
        cache=cache,
        index_dir=index_dir,
    )
    first_report = await first.index(chunks)
    assert first_report.errors == []

    class _DifferentDenseModel(FakeDenseEmbeddingProvider):
        model_name = "a-different-dense-model"

    second = Indexer(
        client=client,
        dense_provider=_DifferentDenseModel(),
        sparse_provider=FakeSparseEmbeddingProvider(),
        cache=cache,
        index_dir=index_dir,
    )
    second_report = await second.index(chunks)
    assert len(second_report.errors) == 1
    assert "version mismatch" in second_report.errors[0]


@pytest.mark.asyncio
async def test_indexing_multiple_batches(
    indexer: tuple[Indexer, QdrantClient, EmbeddingCache],
) -> None:
    idx, client, _cache = indexer
    idx._batch_size = 2  # force multiple batches for a small chunk count
    chunks = [(_chunk(f"c{i}", f"content number {i}", f"h{i}"), "heading_aware") for i in range(5)]
    report = await idx.index(chunks)
    assert report.chunks_upserted == 5
    info = client.get_collection(COLLECTION_NAME)
    assert info.points_count == 5


def test_ensure_collection_is_idempotent(tmp_path: Path) -> None:
    client = QdrantClient(path=str(tmp_path / "qdrant"))
    ensure_collection(client, dense_dim=8)
    ensure_collection(client, dense_dim=8)  # must not raise on second call
    assert client.collection_exists(COLLECTION_NAME)
    client.close()
