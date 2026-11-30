from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agentforge.core.errors import DocumentParsingError
from agentforge.ingestion.connectors.base import FetchedItem, SourceItem
from agentforge.ingestion.parsers.structured_log import LogParser, TabularParser


def _fetched(content: bytes, relative_path: str) -> FetchedItem:
    item = SourceItem(source_name="s", relative_path=relative_path, uri=f"file:///{relative_path}")
    return FetchedItem(item=item, content=content, fetched_at=datetime.now(UTC))


def test_log_parser_supports_log_extension() -> None:
    parser = LogParser()
    assert parser.supports("Linux_2k.log") is True
    assert parser.supports("Linux_2k.csv") is False


def test_log_parser_detects_syslog_timestamp_format() -> None:
    content = (
        b"Jun 14 15:16:01 combo sshd(pam_unix)[19939]: authentication failure\n"
        b"Jun 14 15:16:02 combo sshd(pam_unix)[19940]: authentication failure\n"
    )
    document = LogParser().parse(_fetched(content, "Linux/Linux_2k.log"), source_type="github_api")

    assert document.metadata.document_type == "log_dataset"
    assert document.metadata.extra["line_count"] == 2
    assert document.metadata.extra["detected_timestamp_format"] == "syslog"
    assert document.content == content.decode()


def test_log_parser_handles_unrecognized_format() -> None:
    content = b"no timestamp here\njust free text\n"
    document = LogParser().parse(_fetched(content, "weird.log"), source_type="local_directory")
    assert document.metadata.extra["detected_timestamp_format"] is None


def test_log_parser_handles_empty_file() -> None:
    document = LogParser().parse(_fetched(b"", "empty.log"), source_type="local_directory")
    assert document.metadata.extra["line_count"] == 0
    assert document.metadata.extra["detected_timestamp_format"] is None


def test_tabular_parser_extracts_header_and_row_count() -> None:
    content = b"Content,EventId,EventTemplate\nfoo,E1,<*>\nbar,E2,<*>\n"
    document = TabularParser().parse(
        _fetched(content, "Linux_2k.log_structured.csv"), source_type="github_api"
    )

    assert document.metadata.document_type == "tabular"
    assert document.metadata.extra["columns"] == ["Content", "EventId", "EventTemplate"]
    assert document.metadata.extra["row_count"] == 2


def test_tabular_parser_handles_empty_file() -> None:
    document = TabularParser().parse(_fetched(b"", "empty.csv"), source_type="local_directory")
    assert document.metadata.extra["columns"] == []
    assert document.metadata.extra["row_count"] == 0


def test_tabular_parser_non_utf8_raises() -> None:
    with pytest.raises(DocumentParsingError):
        TabularParser().parse(_fetched(b"\xff\xfe", "bad.csv"), source_type="local_directory")
