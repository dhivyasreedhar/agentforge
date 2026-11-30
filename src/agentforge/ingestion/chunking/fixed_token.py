"""Fixed-token chunking: the baseline. Pure token windows of `target_tokens`
with `overlap_tokens` of repeat between consecutive windows — no awareness of
headings, functions, lines, or anything else. Every other strategy exists to
improve on this; it's kept simple deliberately so the comparison in
docs/CHUNKING_ANALYSIS.md has a real, unstructured baseline to improve on.
"""

from __future__ import annotations

from agentforge.core.models import Chunk, ChunkingStrategy, Document
from agentforge.ingestion.chunking.base import (
    apply_filters_and_dedup,
    build_chunk,
    line_range_for_offset,
    line_start_offsets,
)
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.tokenizer import decode, encode


class FixedTokenChunker:
    strategy_name: ChunkingStrategy = "fixed_token"

    def supports(self, _document: Document) -> bool:
        return True  # the universal fallback — applies to any document type

    def chunk(self, document: Document, config: ChunkingConfig) -> list[Chunk]:
        tokens = encode(document.content)
        if not tokens:
            return []

        step = max(1, config.target_tokens - config.overlap_tokens)
        windows: list[tuple[int, int]] = []
        start = 0
        while start < len(tokens):
            end = min(start + config.target_tokens, len(tokens))
            windows.append((start, end))
            if end == len(tokens):
                break
            start += step

        line_starts = line_start_offsets(document.content)
        raw_chunks: list[Chunk] = []
        for index, (start_tok, end_tok) in enumerate(windows):
            text = decode(tokens[start_tok:end_tok])
            char_offset = len(decode(tokens[:start_tok]))
            start_line, end_line = line_range_for_offset(
                line_starts, char_offset, char_offset + len(text)
            )
            raw_chunks.append(
                build_chunk(
                    document,
                    strategy=self.strategy_name,
                    chunk_index=index,
                    content=text,
                    start_line=start_line,
                    end_line=end_line,
                )
            )
        return apply_filters_and_dedup(raw_chunks, config)
