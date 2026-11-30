from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agentforge.core.errors import DocumentParsingError
from agentforge.ingestion.connectors.base import FetchedItem, SourceItem
from agentforge.ingestion.parsers.source_code import SourceCodeParser, detect_language


def _fetched(content: bytes, relative_path: str) -> FetchedItem:
    item = SourceItem(source_name="s", relative_path=relative_path, uri=f"file:///{relative_path}")
    return FetchedItem(item=item, content=content, fetched_at=datetime.now(UTC))


@pytest.mark.parametrize(
    ("path", "language"),
    [
        ("main.py", "python"),
        ("server.go", "go"),
        ("index.ts", "typescript"),
        ("Dockerfile", "dockerfile"),
        ("Makefile", "makefile"),
        ("unknown.xyz", None),
    ],
)
def test_detect_language(path: str, language: str | None) -> None:
    assert detect_language(path) == language


def test_supports_matches_detect_language() -> None:
    parser = SourceCodeParser()
    assert parser.supports("main.py") is True
    assert parser.supports("unknown.xyz") is False


def test_parse_preserves_content_and_counts_lines() -> None:
    content = b"line one\nline two\nline three\n"
    document = SourceCodeParser().parse(
        _fetched(content, "pkg/main.go"), source_type="git_repository"
    )

    assert document.content == content.decode()
    assert document.metadata.document_type == "source_code"
    assert document.metadata.language == "go"
    assert document.metadata.extra["line_count"] == 3
    assert document.metadata.title == "main.go"


def test_binary_content_raises_document_parsing_error() -> None:
    content = bytes(range(256))
    with pytest.raises(DocumentParsingError):
        SourceCodeParser().parse(_fetched(content, "binary.py"), source_type="git_repository")
