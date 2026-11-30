"""Recursive structure-aware chunking: cascades through separators
(paragraph → line → sentence → word) to keep chunks near `target_tokens`
without cutting mid-sentence where avoidable, protects fenced code blocks as
atomic units, and falls back to fixed-token splitting only for a single
unit that's still over `max_tokens`. See `base.recursive_split` for the
actual algorithm — this class is a thin per-document wrapper around it.
"""

from __future__ import annotations

from agentforge.core.models import Chunk, ChunkingStrategy, Document
from agentforge.ingestion.chunking.base import (
    TextSpan,
    apply_filters_and_dedup,
    build_chunk,
    line_range_for_offset,
    line_start_offsets,
    recursive_split,
)
from agentforge.ingestion.chunking.config import ChunkingConfig


class RecursiveChunker:
    strategy_name: ChunkingStrategy = "recursive"

    def supports(self, _document: Document) -> bool:
        return True  # applies to any text, structured or not

    def chunk(self, document: Document, config: ChunkingConfig) -> list[Chunk]:
        if not document.content.strip():
            return []

        span = TextSpan(document.content, 0, len(document.content))
        pieces = recursive_split(span, config)
        line_starts = line_start_offsets(document.content)

        raw_chunks: list[Chunk] = []
        for index, piece in enumerate(pieces):
            start_line, end_line = line_range_for_offset(line_starts, piece.start, piece.end)
            raw_chunks.append(
                build_chunk(
                    document,
                    strategy=self.strategy_name,
                    chunk_index=index,
                    content=piece.text,
                    start_line=start_line,
                    end_line=end_line,
                )
            )
        return apply_filters_and_dedup(raw_chunks, config)
