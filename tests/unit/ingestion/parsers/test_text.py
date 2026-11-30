from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agentforge.core.errors import DocumentParsingError
from agentforge.ingestion.connectors.base import FetchedItem, SourceItem
from agentforge.ingestion.parsers.text import TextParser


def _fetched(content: bytes, relative_path: str) -> FetchedItem:
    item = SourceItem(source_name="s", relative_path=relative_path, uri=f"file:///{relative_path}")
    return FetchedItem(item=item, content=content, fetched_at=datetime.now(UTC))


def test_supports_everything() -> None:
    assert TextParser().supports("whatever.unknown-extension") is True


def test_parses_plain_text_content() -> None:
    document = TextParser().parse(
        _fetched(b"hello world", "notes.cfg"), source_type="local_directory"
    )
    assert document.content == "hello world"
    assert document.metadata.document_type == "text"
    assert document.metadata.title == "notes.cfg"


def test_binary_content_raises_document_parsing_error() -> None:
    with pytest.raises(DocumentParsingError):
        TextParser().parse(_fetched(bytes(range(256)), "image.bin"), source_type="local_directory")
