from __future__ import annotations

from datetime import UTC, datetime

from agentforge.core.models import Document, DocumentMetadata
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.fixed_token import FixedTokenChunker
from agentforge.ingestion.chunking.tokenizer import count_tokens


def _doc(content: str, document_type: str = "text") -> Document:
    return Document(
        document_id="doc1",
        metadata=DocumentMetadata(
            source_name="s",
            source_type="local_directory",
            source_uri="file:///a.txt",
            source_revision="abc123",
            content_hash="x",
            ingested_at=datetime.now(UTC),
            document_type=document_type,  # type: ignore[arg-type]
        ),
        content=content,
        byte_size=len(content),
    )


def test_supports_every_document_type() -> None:
    chunker = FixedTokenChunker()
    for doc_type in ("markdown", "html", "source_code", "log_dataset", "tabular", "text"):
        assert chunker.supports(_doc("x", doc_type)) is True


def test_empty_document_produces_no_chunks() -> None:
    chunks = FixedTokenChunker().chunk(_doc(""), ChunkingConfig())
    assert chunks == []


def test_chunks_respect_target_token_size() -> None:
    content = "word " * 500
    config = ChunkingConfig(target_tokens=100, overlap_tokens=10, min_tokens=1)
    chunks = FixedTokenChunker().chunk(_doc(content), config)

    assert len(chunks) > 1
    for chunk in chunks[:-1]:  # every chunk but the last is exactly at target
        assert chunk.metadata.token_count == 100
    assert all(c.metadata.token_count <= 100 for c in chunks)


def test_every_field_is_populated() -> None:
    chunks = FixedTokenChunker().chunk(
        _doc("hello world, this is content"), ChunkingConfig(min_tokens=1)
    )
    [chunk] = chunks
    assert chunk.chunk_id
    assert chunk.metadata.parent_document_id == "doc1"
    assert chunk.metadata.source_location.startswith("file:///a.txt#L")
    assert chunk.metadata.source_revision == "abc123"
    assert chunk.metadata.token_count == count_tokens(chunk.content)
    assert chunk.metadata.chunk_index == 0
    assert chunk.metadata.content_hash
    assert chunk.metadata.parent_chunk_id is None
    assert chunk.metadata.strategy == "fixed_token"


def test_chunk_ids_are_stable_across_runs() -> None:
    doc = _doc("word " * 500)
    config = ChunkingConfig(target_tokens=50, overlap_tokens=5, min_tokens=1)
    first = [c.chunk_id for c in FixedTokenChunker().chunk(doc, config)]
    second = [c.chunk_id for c in FixedTokenChunker().chunk(doc, config)]
    assert first == second


def test_deduplication_can_be_disabled() -> None:
    content = ("Same paragraph repeated verbatim as filler text. " * 1) * 1
    doc = _doc("\n\n".join([content] * 3))
    with_dedup = FixedTokenChunker().chunk(
        doc, ChunkingConfig(target_tokens=10, overlap_tokens=0, min_tokens=1, deduplicate=True)
    )
    without_dedup = FixedTokenChunker().chunk(
        doc, ChunkingConfig(target_tokens=10, overlap_tokens=0, min_tokens=1, deduplicate=False)
    )
    assert len(without_dedup) >= len(with_dedup)
