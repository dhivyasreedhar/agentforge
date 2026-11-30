from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agentforge.core.errors import DocumentParsingError
from agentforge.ingestion.connectors.base import FetchedItem, SourceItem
from agentforge.ingestion.parsers.markdown import MarkdownParser


def _fetched(content: bytes, relative_path: str = "docs/a.md") -> FetchedItem:
    item = SourceItem(source_name="s", relative_path=relative_path, uri="file:///a.md")
    return FetchedItem(item=item, content=content, fetched_at=datetime.now(UTC))


def test_supports_markdown_extensions() -> None:
    parser = MarkdownParser()
    assert parser.supports("a.md") is True
    assert parser.supports("a.MARKDOWN") is True
    assert parser.supports("a.txt") is False


def test_extracts_frontmatter_title_and_lang() -> None:
    content = b"---\ntitle: Hello World\nlang: en\n---\nBody text here.\n"
    document = MarkdownParser().parse(_fetched(content), source_type="local_directory")

    assert document.metadata.title == "Hello World"
    assert document.metadata.language == "en"
    assert document.metadata.document_type == "markdown"
    assert document.content.strip() == "Body text here."
    assert document.metadata.extra["frontmatter"]["title"] == "Hello World"


def test_falls_back_to_first_heading_when_no_frontmatter_title() -> None:
    content = b"# My Heading\n\nSome text.\n"
    document = MarkdownParser().parse(_fetched(content), source_type="local_directory")
    assert document.metadata.title == "My Heading"


def test_falls_back_to_filename_when_no_title_or_heading() -> None:
    content = b"Just a paragraph, no heading.\n"
    document = MarkdownParser().parse(
        _fetched(content, relative_path="docs/some-file.md"), source_type="local_directory"
    )
    assert document.metadata.title == "some-file"


def test_malformed_frontmatter_does_not_fail_ingestion() -> None:
    content = b"---\ntitle: [unclosed\n---\nBody survives.\n"
    document = MarkdownParser().parse(_fetched(content), source_type="local_directory")
    assert "Body survives." in document.content
    assert "_frontmatter_parse_error" in document.metadata.extra["frontmatter"]


def test_non_utf8_content_raises_document_parsing_error() -> None:
    content = b"\xff\xfe not valid utf-8"
    with pytest.raises(DocumentParsingError):
        MarkdownParser().parse(_fetched(content), source_type="local_directory")
