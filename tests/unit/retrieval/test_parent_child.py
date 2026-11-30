"""ParentChildRetriever: a self-contained setup (not the shared
`populated_qdrant` fixture, since that has no parent_chunk_id links) — a
child chunk indexed in Qdrant with `parent_chunk_id` set, and that parent's
full content written to a real `parent_child` chunks.jsonl on disk, matching
what the Phase 4 chunking subsystem actually produces.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from qdrant_client import QdrantClient

from agentforge.core.config import Settings
from agentforge.core.models import Chunk, ChunkMetadata
from agentforge.ingestion.embedding.cache import EmbeddingCache
from agentforge.ingestion.embedding.indexer import Indexer
from agentforge.ingestion.embedding.qdrant_schema import get_async_qdrant_client
from agentforge.retrieval.dense import DenseRetriever
from agentforge.retrieval.parent_child import ParentChildRetriever
from tests.fakes import FakeDenseEmbeddingProvider, FakeSparseEmbeddingProvider


def _child_chunk(chunk_id: str, parent_chunk_id: str, content: str) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        metadata=ChunkMetadata(
            parent_document_id="doc-1",
            source_location="file:///doc.md#L5-L6",
            token_count=len(content.split()),
            chunk_index=1,
            content_hash=f"hash-{chunk_id}",
            strategy="parent_child",
            document_type="markdown",
            parent_chunk_id=parent_chunk_id,
        ),
        content=content,
    )


def _parent_chunk(chunk_id: str, content: str) -> Chunk:
    return Chunk(
        chunk_id=chunk_id,
        metadata=ChunkMetadata(
            parent_document_id="doc-1",
            source_location="file:///doc.md#L1-L10",
            heading_context=["Configuration"],
            token_count=len(content.split()),
            chunk_index=0,
            content_hash=f"hash-{chunk_id}",
            strategy="parent_child",
            document_type="markdown",
        ),
        content=content,
    )


@pytest_asyncio.fixture
async def source_with_parent_child(tmp_path: Path) -> tuple[Settings, str, str]:
    """Returns (settings, source_name, qdrant_path)."""

    settings = Settings(app_env="test", data_dir=tmp_path / "data")
    source_name = "src-pc"
    qdrant_path = str(tmp_path / "qdrant")

    parent = _parent_chunk(
        "parent-1",
        "Full configuration section with kubernetes pod namespace details and more context.",
    )
    child = _child_chunk("child-1", "parent-1", "kubernetes pod namespace")

    pc_path = (
        settings.data_dir / "processed" / source_name / "chunks" / "parent_child" / "chunks.jsonl"
    )
    pc_path.parent.mkdir(parents=True, exist_ok=True)
    with pc_path.open("w", encoding="utf-8") as handle:
        handle.write(parent.model_dump_json() + "\n")
        handle.write(child.model_dump_json() + "\n")

    sync_client = QdrantClient(path=qdrant_path)
    cache = EmbeddingCache(tmp_path / "cache.db")
    indexer = Indexer(
        client=sync_client,
        dense_provider=FakeDenseEmbeddingProvider(),
        sparse_provider=FakeSparseEmbeddingProvider(),
        cache=cache,
        index_dir=tmp_path / "index",
    )
    report = await indexer.index([(child, "parent_child")])
    assert report.errors == []
    sync_client.close()
    cache.close()
    return settings, source_name, qdrant_path


@pytest.mark.asyncio
async def test_parent_child_expands_to_parent_content(
    source_with_parent_child: tuple[Settings, str, str],
) -> None:
    settings, source_name, qdrant_path = source_with_parent_child
    async_client = get_async_qdrant_client(settings, local_path=qdrant_path)
    try:
        dense = DenseRetriever(client=async_client, embedder=FakeDenseEmbeddingProvider())
        retriever = ParentChildRetriever(
            base_retriever=dense, source_name=source_name, settings=settings
        )
        results = await retriever.retrieve("kubernetes pod namespace", 1)

        assert len(results) == 1
        result = results[0]
        assert result.chunk_id == "parent-1"  # expanded to the parent's id
        assert "Full configuration section" in result.content  # parent's full content
        assert result.expanded_from_child_id == "child-1"
        assert result.heading_context == ["Configuration"]
        assert result.strategy == "parent_child"
    finally:
        await async_client.close()


@pytest.mark.asyncio
async def test_parent_child_with_missing_parent_file_falls_back_gracefully(
    tmp_path: Path,
) -> None:
    """If a chunk has a parent_chunk_id but no parent_child chunks.jsonl
    exists for the given source name (e.g. misconfiguration), the retriever
    must not crash — it returns the child's own content instead of expanding.
    """

    settings = Settings(app_env="test", data_dir=tmp_path / "data")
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
    child = _child_chunk("child-orphan", "nonexistent-parent", "kubernetes pod")
    await indexer.index([(child, "parent_child")])
    sync_client.close()
    cache.close()

    async_client = get_async_qdrant_client(settings, local_path=qdrant_path)
    try:
        dense = DenseRetriever(client=async_client, embedder=FakeDenseEmbeddingProvider())
        retriever = ParentChildRetriever(
            base_retriever=dense, source_name="src-missing", settings=settings
        )
        results = await retriever.retrieve("kubernetes pod", 1)
        assert len(results) == 1
        assert results[0].chunk_id == "child-orphan"  # unexpanded fallback
    finally:
        await async_client.close()
