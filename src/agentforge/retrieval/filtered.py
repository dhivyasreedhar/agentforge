"""Metadata-filtered retrieval: wraps any base retriever (dense, sparse, or
hybrid) with a Qdrant `Filter`, so queries can be scoped to a document type,
source, or heading — e.g. "only search markdown docs" or "only chunks under
'## Troubleshooting'".
"""

from __future__ import annotations

from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue

from agentforge.core.models import DocumentType, RetrievalResult
from agentforge.retrieval.dense import DenseRetriever
from agentforge.retrieval.sparse import SparseRetriever


def build_filter(
    *,
    document_type: DocumentType | None = None,
    document_types: list[DocumentType] | None = None,
) -> Filter | None:
    """Builds a Qdrant `Filter` from the document-type filter dimension — the
    one dimension Qdrant can apply server-side from this project's payload.
    `source_location_prefix` (below) has no native Qdrant "startswith" match,
    so `FilteredRetriever` applies it client-side instead of pretending a
    server-side prefix filter exists. Returns None if nothing was specified.
    """

    must: list[FieldCondition] = []
    if document_type is not None:
        must.append(FieldCondition(key="document_type", match=MatchValue(value=document_type)))
    if document_types:
        type_values: list[str] = [str(t) for t in document_types]
        must.append(FieldCondition(key="document_type", match=MatchAny(any=type_values)))
    if not must:
        return None
    return Filter(must=must)  # type: ignore[arg-type]


class FilteredRetriever:
    """Metadata-filtered retrieval over a dense or sparse base retriever."""

    def __init__(self, *, base_retriever: DenseRetriever | SparseRetriever) -> None:
        self._base = base_retriever

    async def retrieve(
        self,
        query: str,
        k: int | None = None,
        *,
        document_type: DocumentType | None = None,
        document_types: list[DocumentType] | None = None,
        source_location_prefix: str | None = None,
    ) -> list[RetrievalResult]:
        query_filter = build_filter(document_type=document_type, document_types=document_types)
        results = await self._base.retrieve(query, k, query_filter=query_filter)
        if source_location_prefix is not None:
            results = [r for r in results if r.source_location.startswith(source_location_prefix)]
        return [r.model_copy(update={"strategy": "filtered"}) for r in results]
