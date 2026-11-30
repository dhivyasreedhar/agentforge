"""Heading-aware technical document chunking: markdown (and HTML, since
`ingestion/parsers/html.py` now emits the same `#`/`##` markers) split by
heading hierarchy. One chunk per section by default — a "Troubleshooting" or
"Configuration" section that fits within `target_tokens` is preserved whole,
with its heading as `heading_context`; a section too large is further split
via the shared recursive splitter (`base.recursive_split`), with every
resulting sub-chunk still carrying that section's full heading breadcrumb.
"""

from __future__ import annotations

import re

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
from agentforge.ingestion.chunking.tokenizer import count_tokens

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)


class _Section:
    __slots__ = ("breadcrumb", "end", "start")

    def __init__(self, breadcrumb: list[str], start: int, end: int) -> None:
        self.breadcrumb = breadcrumb
        self.start = start
        self.end = end


def _sections(content: str) -> list[_Section]:
    headings = [
        (m.start(), len(m.group(1)), m.group(2).strip()) for m in _HEADING_RE.finditer(content)
    ]
    if not headings:
        return [_Section([], 0, len(content))] if content.strip() else []

    sections: list[_Section] = []
    if headings[0][0] > 0:
        preamble = content[: headings[0][0]]
        if preamble.strip():
            sections.append(_Section([], 0, headings[0][0]))

    stack: list[tuple[int, str]] = []
    for i, (start, level, title) in enumerate(headings):
        stack = [entry for entry in stack if entry[0] < level]
        stack.append((level, title))
        end = headings[i + 1][0] if i + 1 < len(headings) else len(content)
        sections.append(_Section([t for _, t in stack], start, end))
    return sections


class HeadingAwareChunker:
    strategy_name: ChunkingStrategy = "heading_aware"

    def supports(self, document: Document) -> bool:
        return document.metadata.document_type in ("markdown", "html")

    def chunk(self, document: Document, config: ChunkingConfig) -> list[Chunk]:
        content = document.content
        if not content.strip():
            return []

        line_starts = line_start_offsets(content)
        raw_chunks: list[Chunk] = []
        chunk_index = 0

        for section in _sections(content):
            section_text = content[section.start : section.end]
            if count_tokens(section_text) <= config.target_tokens:
                pieces = [TextSpan(section_text, section.start, section.end)]
            else:
                pieces = recursive_split(TextSpan(section_text, section.start, section.end), config)
            for piece in pieces:
                start_line, end_line = line_range_for_offset(line_starts, piece.start, piece.end)
                raw_chunks.append(
                    build_chunk(
                        document,
                        strategy=self.strategy_name,
                        chunk_index=chunk_index,
                        content=piece.text,
                        start_line=start_line,
                        end_line=end_line,
                        heading_context=section.breadcrumb,
                    )
                )
                chunk_index += 1

        return apply_filters_and_dedup(raw_chunks, config)
