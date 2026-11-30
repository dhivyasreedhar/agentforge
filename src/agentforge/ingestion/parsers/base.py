"""The DocumentParser protocol and a shared constructor for Document/
DocumentMetadata, so every parser builds those consistently.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

from agentforge.core.models import Document, DocumentMetadata, DocumentType, SourceType
from agentforge.ingestion.connectors.base import FetchedItem
from agentforge.ingestion.hashing import content_hash, document_id_for


@runtime_checkable
class DocumentParser(Protocol):
    """`supports` lets the registry pick a parser by content, not just by file
    extension, if that's ever needed; today every parser is selected by
    extension (see `registry.py`) and `supports` is a straightforward
    extension check for consistency.
    """

    def supports(self, relative_path: str) -> bool: ...

    def parse(self, fetched: FetchedItem, *, source_type: SourceType) -> Document: ...


def make_document(
    fetched: FetchedItem,
    *,
    source_type: SourceType,
    document_type: DocumentType,
    content: str,
    title: str | None = None,
    language: str | None = None,
    extra: dict[str, Any] | None = None,
) -> Document:
    item = fetched.item
    metadata = DocumentMetadata(
        source_name=item.source_name,
        source_type=source_type,
        source_uri=item.uri,
        source_revision=item.revision,
        content_hash=content_hash(fetched.content),
        ingested_at=datetime.now(UTC),
        document_type=document_type,
        title=title,
        language=language,
        extra=extra or {},
    )
    return Document(
        document_id=document_id_for(item.source_name, item.relative_path),
        metadata=metadata,
        content=content,
        byte_size=len(fetched.content),
    )
