"""Wires strategy names to chunker instances, and documents the default
strategy per document type that the real pipeline run uses — plus a
"compare" mode that runs every applicable strategy against the same document.
"""

from __future__ import annotations

from agentforge.core.models import ChunkingStrategy, Document, DocumentType
from agentforge.ingestion.chunking.base import Chunker
from agentforge.ingestion.chunking.code_ast import ASTChunker
from agentforge.ingestion.chunking.code_heuristic import HeuristicCodeChunker
from agentforge.ingestion.chunking.fixed_token import FixedTokenChunker
from agentforge.ingestion.chunking.heading_aware import HeadingAwareChunker
from agentforge.ingestion.chunking.parent_child import ParentChildChunker
from agentforge.ingestion.chunking.recursive import RecursiveChunker

_CHUNKERS: dict[ChunkingStrategy, Chunker] = {
    "fixed_token": FixedTokenChunker(),
    "recursive": RecursiveChunker(),
    "heading_aware": HeadingAwareChunker(),
    "ast_code": ASTChunker(),
    "heuristic_code": HeuristicCodeChunker(),
    "parent_child": ParentChildChunker(),
}

_DEFAULT_STRATEGY_BY_TYPE: dict[DocumentType, ChunkingStrategy] = {
    "markdown": "heading_aware",
    "html": "heading_aware",
    "source_code": "ast_code",  # overridden to heuristic_code below when language != python
    "log_dataset": "recursive",
    "tabular": "recursive",
    "text": "recursive",
}

ALL_STRATEGY_NAMES: tuple[ChunkingStrategy, ...] = tuple(_CHUNKERS)


def get_chunker(strategy: ChunkingStrategy) -> Chunker:
    return _CHUNKERS[strategy]


def default_strategy_for(document: Document) -> ChunkingStrategy:
    """The strategy the real (non-compare) pipeline run uses for this document."""

    if document.metadata.document_type == "source_code" and document.metadata.language != "python":
        return "heuristic_code"
    return _DEFAULT_STRATEGY_BY_TYPE[document.metadata.document_type]


def applicable_strategies(document: Document) -> list[ChunkingStrategy]:
    """Every strategy whose `supports(document)` is True — what "compare" mode
    runs for one document, so the comparison is a real side-by-side rather
    than just whichever default happened to run.
    """

    return [name for name, chunker in _CHUNKERS.items() if chunker.supports(document)]
