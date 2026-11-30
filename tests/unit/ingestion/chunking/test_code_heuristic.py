from __future__ import annotations

from datetime import UTC, datetime

from agentforge.core.models import Document, DocumentMetadata
from agentforge.ingestion.chunking.code_heuristic import HeuristicCodeChunker
from agentforge.ingestion.chunking.config import ChunkingConfig


def _doc(content: str, language: str | None = "ruby") -> Document:
    return Document(
        document_id="doc1",
        metadata=DocumentMetadata(
            source_name="s",
            source_type="git_repository",
            source_uri="file:///a.rb",
            content_hash="x",
            ingested_at=datetime.now(UTC),
            document_type="source_code",
            language=language,
        ),
        content=content,
        byte_size=len(content),
    )


def test_supports_non_python_only() -> None:
    chunker = HeuristicCodeChunker()
    assert chunker.supports(_doc("x", "ruby")) is True
    assert chunker.supports(_doc("x", None)) is True
    assert chunker.supports(_doc("x", "python")) is False


def test_empty_document_produces_no_chunks() -> None:
    assert HeuristicCodeChunker().chunk(_doc(""), ChunkingConfig()) == []


def test_finds_ruby_class_and_method_through_nested_blocks() -> None:
    content = (
        "require 'json'\n\n"
        "class Notifier\n"
        "  def notify(id)\n"
        "    tracer.in_span('x') do |span|\n"
        "      if id > 0\n"
        "        puts id\n"
        "      end\n"
        "    end\n"
        "  end\n"
        "end\n\n"
        "def helper(x)\n"
        "  x * 2\n"
        "end\n"
    )
    chunks = HeuristicCodeChunker().chunk(_doc(content), ChunkingConfig(min_tokens=1))
    contexts = [tuple(c.metadata.heading_context) for c in chunks]

    assert ("Notifier",) in contexts
    assert ("helper",) in contexts
    # the Notifier chunk must contain its nested do/if/end blocks intact
    notifier_chunk = next(c for c in chunks if c.metadata.heading_context == ["Notifier"])
    assert "tracer.in_span" in notifier_chunk.content
    assert notifier_chunk.content.count("end") == 4  # if-end, do-end, def-end, class-end


def test_go_style_func_with_braces() -> None:
    content = """package main

func add(a, b int) int {
\tif a > 0 {
\t\treturn a + b
\t}
\treturn b
}
"""
    chunks = HeuristicCodeChunker().chunk(
        _doc(content, language="go"), ChunkingConfig(min_tokens=1)
    )
    contexts = [tuple(c.metadata.heading_context) for c in chunks]
    assert ("add",) in contexts


def test_content_with_no_recognizable_boundaries_is_one_chunk() -> None:
    content = "# just comments\n# no def or class here\nx = 1\n"
    chunks = HeuristicCodeChunker().chunk(_doc(content), ChunkingConfig(min_tokens=1))
    assert len(chunks) == 1
    assert chunks[0].metadata.heading_context == []
