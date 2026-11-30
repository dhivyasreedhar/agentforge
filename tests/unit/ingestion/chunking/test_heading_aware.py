from __future__ import annotations

from datetime import UTC, datetime

from agentforge.core.models import Document, DocumentMetadata
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.heading_aware import HeadingAwareChunker


def _doc(content: str, document_type: str = "markdown") -> Document:
    return Document(
        document_id="doc1",
        metadata=DocumentMetadata(
            source_name="s",
            source_type="local_directory",
            source_uri="file:///a.md",
            content_hash="x",
            ingested_at=datetime.now(UTC),
            document_type=document_type,  # type: ignore[arg-type]
        ),
        content=content,
        byte_size=len(content),
    )


def test_supports_markdown_and_html_only() -> None:
    chunker = HeadingAwareChunker()
    assert chunker.supports(_doc("x", "markdown")) is True
    assert chunker.supports(_doc("x", "html")) is True
    assert chunker.supports(_doc("x", "source_code")) is False
    assert chunker.supports(_doc("x", "log_dataset")) is False


def test_empty_document_produces_no_chunks() -> None:
    assert HeadingAwareChunker().chunk(_doc(""), ChunkingConfig()) == []


def test_document_with_no_headings_is_one_preamble_chunk() -> None:
    chunks = HeadingAwareChunker().chunk(
        _doc("Just a paragraph, no headings."), ChunkingConfig(min_tokens=1)
    )
    assert len(chunks) == 1
    assert chunks[0].metadata.heading_context == []


def test_nested_headings_produce_a_breadcrumb() -> None:
    content = "# Top\n\nIntro.\n\n## Middle\n\nMid text.\n\n### Bottom\n\nLeaf text.\n"
    chunks = HeadingAwareChunker().chunk(_doc(content), ChunkingConfig(min_tokens=1))

    contexts = [c.metadata.heading_context for c in chunks]
    assert ["Top"] in contexts
    assert ["Top", "Middle"] in contexts
    assert ["Top", "Middle", "Bottom"] in contexts


def test_sibling_heading_pops_the_previous_ones_breadcrumb() -> None:
    content = "# Root\n\n## A\n\nText A.\n\n## B\n\nText B.\n"
    chunks = HeadingAwareChunker().chunk(_doc(content), ChunkingConfig(min_tokens=1))
    contexts = [c.metadata.heading_context for c in chunks]
    assert ["Root", "A"] in contexts
    assert ["Root", "B"] in contexts
    assert ["Root", "A", "B"] not in contexts


def test_oversized_section_is_split_but_keeps_heading_context() -> None:
    big_section = "## Troubleshooting\n\n" + ("Detail sentence here. " * 200)
    chunks = HeadingAwareChunker().chunk(
        _doc(big_section), ChunkingConfig(target_tokens=50, min_tokens=1)
    )
    assert len(chunks) > 1
    assert all(c.metadata.heading_context == ["Troubleshooting"] for c in chunks)
