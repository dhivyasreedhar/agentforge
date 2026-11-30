"""Which chunks actually get indexed: each document's Phase 4 *default* chunking
strategy (already the identified best-fit per document type — see
`ingestion.chunking.registry.default_strategy_for`), plus the `parent_child`
strategy's output indexed separately so `ParentChildRetriever` has real
parent/child links to query over. See docs/RETRIEVAL_ANALYSIS.md for why.
"""

from __future__ import annotations

from agentforge.core.config import Settings
from agentforge.core.models import Chunk, ChunkingStrategy, Document
from agentforge.ingestion.chunking.registry import default_strategy_for


def _load_documents(source_name: str, settings: Settings) -> list[Document]:
    path = settings.data_dir / "processed" / source_name / "documents.jsonl"
    if not path.exists():
        return []
    documents: dict[str, Document] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                document = Document.model_validate_json(line)
                documents[document.document_id] = document
    return list(documents.values())


def _load_chunks(source_name: str, strategy: ChunkingStrategy, settings: Settings) -> list[Chunk]:
    path = settings.data_dir / "processed" / source_name / "chunks" / strategy / "chunks.jsonl"
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [Chunk.model_validate_json(line) for line in handle if line.strip()]


def select_default_chunks(source_name: str, settings: Settings) -> list[tuple[Chunk, str]]:
    """One chunking strategy per document — its default — covering every
    document in the source exactly once.
    """

    documents = _load_documents(source_name, settings)
    default_by_document = {d.document_id: default_strategy_for(d) for d in documents}
    strategies_needed = set(default_by_document.values())

    selected: list[tuple[Chunk, str]] = []
    for strategy in strategies_needed:
        for chunk in _load_chunks(source_name, strategy, settings):
            if default_by_document.get(chunk.metadata.parent_document_id) == strategy:
                selected.append((chunk, strategy))
    return selected


def select_parent_child_chunks(source_name: str, settings: Settings) -> list[Chunk]:
    return _load_chunks(source_name, "parent_child", settings)


def list_ingested_sources(settings: Settings) -> list[str]:
    processed_root = settings.data_dir / "processed"
    if not processed_root.exists():
        return []
    return sorted(
        p.name for p in processed_root.iterdir() if p.is_dir() and (p / "documents.jsonl").exists()
    )
