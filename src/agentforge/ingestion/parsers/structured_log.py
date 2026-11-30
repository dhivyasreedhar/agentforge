"""Structured log dataset parsers. `LogParser` handles raw `.log` files (line/
byte counts, a lightweight timestamp-format detection pass over a sample of
lines); `TabularParser` handles the companion `.csv` files loghub ships
(structured/template indices) via the stdlib `csv` module. Neither does log
parsing/templating itself — that's analysis, which this phase explicitly
excludes.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from agentforge.core.errors import DocumentParsingError
from agentforge.core.models import Document, SourceType
from agentforge.ingestion.connectors.base import FetchedItem
from agentforge.ingestion.parsers.base import make_document

_TIMESTAMP_PATTERNS: dict[str, re.Pattern[str]] = {
    "syslog": re.compile(r"^[A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}"),
    "iso8601": re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"),
    "yymmdd_hms": re.compile(r"^\d{6}\s+\d{6}"),  # e.g. HDFS/OpenStack-style "081109 203615"
}

_SAMPLE_SIZE = 50
_DETECTION_THRESHOLD = 0.5


def _detect_timestamp_format(lines: list[str]) -> str | None:
    sample = [line for line in lines[:_SAMPLE_SIZE] if line]
    if not sample:
        return None
    for name, pattern in _TIMESTAMP_PATTERNS.items():
        matches = sum(1 for line in sample if pattern.match(line))
        if matches / len(sample) >= _DETECTION_THRESHOLD:
            return name
    return None


class LogParser:
    def supports(self, relative_path: str) -> bool:
        return relative_path.lower().endswith(".log")

    def parse(self, fetched: FetchedItem, *, source_type: SourceType) -> Document:
        try:
            text = fetched.content.decode("utf-8", errors="replace")
        except Exception as exc:  # pragma: no cover - decode with errors="replace" never raises
            raise DocumentParsingError(f"{fetched.item.relative_path}: {exc}") from exc

        lines = text.splitlines()
        extra = {
            "line_count": len(lines),
            "detected_timestamp_format": _detect_timestamp_format(lines),
        }
        return make_document(
            fetched,
            source_type=source_type,
            document_type="log_dataset",
            content=text,
            title=Path(fetched.item.relative_path).name,
            extra=extra,
        )


class TabularParser:
    def supports(self, relative_path: str) -> bool:
        return relative_path.lower().endswith(".csv")

    def parse(self, fetched: FetchedItem, *, source_type: SourceType) -> Document:
        try:
            text = fetched.content.decode("utf-8", errors="strict")
        except UnicodeDecodeError as exc:
            raise DocumentParsingError(
                f"{fetched.item.relative_path}: not valid UTF-8: {exc}"
            ) from exc

        try:
            rows = list(csv.reader(io.StringIO(text)))
        except csv.Error as exc:
            raise DocumentParsingError(
                f"{fetched.item.relative_path}: malformed CSV: {exc}"
            ) from exc

        header = rows[0] if rows else []
        extra = {"row_count": max(0, len(rows) - 1), "columns": header}
        return make_document(
            fetched,
            source_type=source_type,
            document_type="tabular",
            content=text,
            title=Path(fetched.item.relative_path).name,
            extra=extra,
        )
