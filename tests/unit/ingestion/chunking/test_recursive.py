from __future__ import annotations

from datetime import UTC, datetime

from agentforge.core.models import Document, DocumentMetadata
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.recursive import RecursiveChunker


def _doc(content: str) -> Document:
    return Document(
        document_id="doc1",
        metadata=DocumentMetadata(
            source_name="s",
            source_type="local_directory",
            source_uri="file:///a.log",
            content_hash="x",
            ingested_at=datetime.now(UTC),
            document_type="log_dataset",
        ),
        content=content,
        byte_size=len(content),
    )


def test_supports_every_document_type() -> None:
    assert RecursiveChunker().supports(_doc("x")) is True


def test_empty_document_produces_no_chunks() -> None:
    assert RecursiveChunker().chunk(_doc(""), ChunkingConfig()) == []


def test_whitespace_only_document_produces_no_chunks() -> None:
    assert RecursiveChunker().chunk(_doc("   \n\n  \n"), ChunkingConfig()) == []


def test_preserves_a_fenced_code_block_intact_in_one_chunk() -> None:
    content = "Some text before.\n\n```python\ndef f():\n    pass\n```\n\nText after."
    config = ChunkingConfig(target_tokens=400, min_tokens=1)
    chunks = RecursiveChunker().chunk(_doc(content), config)
    assert any("```python\ndef f():\n    pass\n```" in c.content for c in chunks)


def test_small_document_is_a_single_chunk() -> None:
    chunks = RecursiveChunker().chunk(
        _doc("one short line of log text"), ChunkingConfig(min_tokens=1)
    )
    assert len(chunks) == 1
    assert chunks[0].metadata.chunk_index == 0


def test_chunk_indices_are_contiguous_from_zero() -> None:
    content = "line of text here. " * 300
    chunks = RecursiveChunker().chunk(
        _doc(content), ChunkingConfig(target_tokens=30, overlap_tokens=5, min_tokens=1)
    )
    assert [c.metadata.chunk_index for c in chunks] == list(range(len(chunks)))
