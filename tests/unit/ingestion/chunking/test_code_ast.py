from __future__ import annotations

from datetime import UTC, datetime

from agentforge.core.models import Document, DocumentMetadata
from agentforge.ingestion.chunking.code_ast import ASTChunker
from agentforge.ingestion.chunking.config import ChunkingConfig


def _doc(content: str, language: str | None = "python") -> Document:
    return Document(
        document_id="doc1",
        metadata=DocumentMetadata(
            source_name="s",
            source_type="git_repository",
            source_uri="file:///a.py",
            content_hash="x",
            ingested_at=datetime.now(UTC),
            document_type="source_code",
            language=language,
        ),
        content=content,
        byte_size=len(content),
    )


def test_supports_python_only() -> None:
    chunker = ASTChunker()
    assert chunker.supports(_doc("x", "python")) is True
    assert chunker.supports(_doc("x", "ruby")) is False
    assert chunker.supports(_doc("x", None)) is False


def test_empty_document_produces_no_chunks() -> None:
    assert ASTChunker().chunk(_doc(""), ChunkingConfig()) == []


def test_top_level_function_and_class_become_separate_chunks() -> None:
    content = (
        '"""Module docstring."""\n\n'
        "import os\n\n\n"
        "def helper(x):\n    return x + 1\n\n\n"
        "class Widget:\n"
        "    def __init__(self):\n        self.count = 0\n\n"
        "    def increment(self):\n        self.count += 1\n"
    )
    chunks = ASTChunker().chunk(_doc(content), ChunkingConfig(min_tokens=1))
    contexts = [c.metadata.heading_context for c in chunks]

    assert [] in contexts  # the module-level docstring + import
    assert ["helper"] in contexts
    assert ["Widget"] in contexts  # small class kept whole


def test_large_class_is_split_into_preamble_and_methods() -> None:
    padding = "    # padding comment line\n" * 40
    content = (
        "class BigWidget:\n"
        f'    """Docstring.\n{padding}    """\n\n'
        "    def method_one(self):\n        return 1\n\n"
        "    def method_two(self):\n        return 2\n"
    )
    chunks = ASTChunker().chunk(_doc(content), ChunkingConfig(target_tokens=20, min_tokens=1))
    contexts = [c.metadata.heading_context for c in chunks]

    assert ["BigWidget"] in contexts  # the preamble/docstring chunk
    assert ["BigWidget", "method_one"] in contexts
    assert ["BigWidget", "method_two"] in contexts


def test_syntax_error_falls_back_to_recursive_split_without_crashing() -> None:
    chunks = ASTChunker().chunk(_doc("def broken(:\n    pass"), ChunkingConfig(min_tokens=1))
    assert len(chunks) >= 1
    assert all(c.metadata.strategy == "ast_code" for c in chunks)
    assert all("ast_parse_failed_fallback" in c.metadata.heading_context[0] for c in chunks)


def test_chunk_ids_are_stable_across_runs() -> None:
    content = "def f():\n    pass\n\n\ndef g():\n    pass\n"
    doc = _doc(content)
    config = ChunkingConfig(min_tokens=1)
    first = [c.chunk_id for c in ASTChunker().chunk(doc, config)]
    second = [c.chunk_id for c in ASTChunker().chunk(doc, config)]
    assert first == second
