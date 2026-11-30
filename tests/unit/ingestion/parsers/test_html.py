from __future__ import annotations

from datetime import UTC, datetime

from agentforge.ingestion.connectors.base import FetchedItem, SourceItem
from agentforge.ingestion.parsers.html import HtmlParser


def _fetched(content: bytes, relative_path: str = "page.html") -> FetchedItem:
    item = SourceItem(source_name="s", relative_path=relative_path, uri="file:///page.html")
    return FetchedItem(item=item, content=content, fetched_at=datetime.now(UTC))


def test_extracts_title_lang_and_visible_text() -> None:
    content = (
        b'<html lang="en"><head><title>My Page</title>'
        b"<style>.x { color: red }</style></head>"
        b"<body><h1>Heading</h1><p>Some text.</p>"
        b"<script>var x = 1;</script></body></html>"
    )
    document = HtmlParser().parse(_fetched(content), source_type="github_api")

    assert document.metadata.title == "My Page"
    assert document.metadata.language == "en"
    assert document.metadata.document_type == "html"
    assert "Heading" in document.content
    assert "Some text." in document.content
    assert "color: red" not in document.content
    assert "var x = 1" not in document.content


def test_handles_malformed_html_leniently() -> None:
    content = b"<html><body><p>Unclosed paragraph<div>Nested without closing"
    document = HtmlParser().parse(_fetched(content), source_type="github_api")
    assert "Unclosed paragraph" in document.content
    assert "Nested without closing" in document.content


def test_document_with_no_title_has_none() -> None:
    content = b"<html><body><p>No title here.</p></body></html>"
    document = HtmlParser().parse(_fetched(content), source_type="github_api")
    assert document.metadata.title is None
