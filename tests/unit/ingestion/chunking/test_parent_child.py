from __future__ import annotations

from datetime import UTC, datetime

from agentforge.core.models import Document, DocumentMetadata
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.parent_child import ParentChildChunker


def _doc(content: str, document_type: str = "markdown", language: str | None = None) -> Document:
    return Document(
        document_id="doc1",
        metadata=DocumentMetadata(
            source_name="s",
            source_type="local_directory",
            source_uri="file:///a.md",
            content_hash="x",
            ingested_at=datetime.now(UTC),
            document_type=document_type,  # type: ignore[arg-type]
            language=language,
        ),
        content=content,
        byte_size=len(content),
    )


def test_supports_markdown_html_and_python_only() -> None:
    chunker = ParentChildChunker()
    assert chunker.supports(_doc("x", "markdown")) is True
    assert chunker.supports(_doc("x", "html")) is True
    assert chunker.supports(_doc("x", "source_code", "python")) is True
    assert chunker.supports(_doc("x", "source_code", "ruby")) is False
    assert chunker.supports(_doc("x", "log_dataset")) is False


def test_small_section_has_no_children() -> None:
    content = "# Title\n\nShort intro.\n"
    chunks = ParentChildChunker().chunk(_doc(content), ChunkingConfig(min_tokens=1))
    assert len(chunks) == 1
    assert chunks[0].metadata.parent_chunk_id is None


def test_large_section_gets_children_pointing_at_the_parent() -> None:
    content = "# Title\n\n## Big Section\n\n" + ("Filler sentence here. " * 100)
    chunks = ParentChildChunker().chunk(
        _doc(content), ChunkingConfig(target_tokens=400, child_target_tokens=50, min_tokens=1)
    )

    parents = [c for c in chunks if c.metadata.parent_chunk_id is None]
    children = [c for c in chunks if c.metadata.parent_chunk_id is not None]
    assert len(parents) >= 1
    assert len(children) >= 1

    big_section_parent = next(
        p for p in parents if p.metadata.heading_context == ["Title", "Big Section"]
    )
    assert all(
        c.metadata.parent_chunk_id == big_section_parent.chunk_id
        for c in children
        if c.metadata.heading_context == ["Title", "Big Section"]
    )


def test_python_class_becomes_parent_with_method_children() -> None:
    padding = "    # padding\n" * 60
    content = (
        "class Big:\n"
        f'    """Doc.\n{padding}    """\n\n'
        "    def method_one(self):\n        return 1\n"
    )
    chunks = ParentChildChunker().chunk(
        _doc(content, "source_code", "python"),
        ChunkingConfig(target_tokens=30, child_target_tokens=15, min_tokens=1),
    )
    assert any(
        c.metadata.heading_context == ["Big"] and c.metadata.parent_chunk_id is None for c in chunks
    )


def test_empty_document_produces_no_chunks() -> None:
    assert ParentChildChunker().chunk(_doc(""), ChunkingConfig()) == []
