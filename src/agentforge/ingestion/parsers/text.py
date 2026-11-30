"""Fallback parser for any file extension none of the other parsers claim.
Keeps ingestion resilient to unexpected file types (a stray `.cfg`, a `.txt`
README) instead of failing the whole run — the content is still captured,
just without type-specific metadata extraction.
"""

from __future__ import annotations

from pathlib import Path

from agentforge.core.errors import DocumentParsingError
from agentforge.core.models import Document, SourceType
from agentforge.ingestion.connectors.base import FetchedItem
from agentforge.ingestion.parsers.base import make_document


class TextParser:
    def supports(self, relative_path: str) -> bool:
        return True  # the catch-all — registry only reaches this after every other parser declines

    def parse(self, fetched: FetchedItem, *, source_type: SourceType) -> Document:
        try:
            text = fetched.content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DocumentParsingError(
                f"{fetched.item.relative_path}: not valid UTF-8 and no parser claims this "
                f"extension — likely a binary file; skipping"
            ) from exc

        return make_document(
            fetched,
            source_type=source_type,
            document_type="text",
            content=text,
            title=Path(fetched.item.relative_path).name,
        )
