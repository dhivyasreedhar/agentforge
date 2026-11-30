"""Heuristic source-code chunking for every ingested language other than
Python — explicitly **not** AST-based, unlike `code_ast.ASTChunker`. It finds
`def`/`class`/`module`/`func` boundaries with regex and matches each one's
closing block by looking for the same indentation level, which works for
reasonably-formatted code (verified against the real Ruby file in this
project's corpus — see docs/CHUNKING_ANALYSIS.md) but is not a real parser:
it does not understand strings, comments, or heredocs, so a boundary keyword
appearing inside one of those could misfire. A real multi-language answer
would be tree-sitter; that's a deferred improvement, not built this phase.
"""

from __future__ import annotations

import re

from agentforge.core.models import Chunk, ChunkingStrategy, Document
from agentforge.ingestion.chunking.base import (
    TextSpan,
    apply_filters_and_dedup,
    build_chunk,
    recursive_split,
)
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.tokenizer import count_tokens

# One pattern per boundary keyword style. Each group must be named "name".
_BOUNDARY_PATTERNS = [
    re.compile(r"^(?P<indent>[ \t]*)(?:def|class|module)\s+(?P<name>[\w.:!?]+)", re.MULTILINE),
    re.compile(r"^(?P<indent>[ \t]*)func\s+(?:\([^)]*\)\s*)?(?P<name>\w+)\s*\(", re.MULTILINE),
]


class _Boundary:
    __slots__ = ("end_line", "name", "start_line")

    def __init__(self, name: str, start_line: int, end_line: int) -> None:
        self.name = name
        self.start_line = start_line
        self.end_line = end_line


def _find_boundaries(lines: list[str]) -> list[_Boundary]:
    text = "".join(lines)
    matches = [
        (m.start(), m.group("indent"), m.group("name"))
        for pattern in _BOUNDARY_PATTERNS
        for m in pattern.finditer(text)
    ]
    matches.sort(key=lambda m: m[0])

    boundaries: list[_Boundary] = []
    for char_offset, indent, name in matches:
        start_line = text[:char_offset].count("\n")
        uses_braces = "{" in lines[start_line] and "end" not in lines[start_line]
        end_line = _find_block_end(lines, start_line, indent, uses_braces)
        boundaries.append(_Boundary(name, start_line, end_line))
    return boundaries


def _find_block_end(lines: list[str], start_line: int, indent: str, uses_braces: bool) -> int:
    if uses_braces:
        depth = lines[start_line].count("{") - lines[start_line].count("}")
        for i in range(start_line + 1, len(lines)):
            depth += lines[i].count("{") - lines[i].count("}")
            if depth <= 0:
                return i
        return len(lines) - 1

    end_pattern = re.compile(rf"^{re.escape(indent)}end\b")
    for i in range(start_line + 1, len(lines)):
        if end_pattern.match(lines[i]):
            return i
    return len(lines) - 1


class HeuristicCodeChunker:
    strategy_name: ChunkingStrategy = "heuristic_code"

    def supports(self, document: Document) -> bool:
        return (
            document.metadata.document_type == "source_code"
            and document.metadata.language != "python"
        )

    def chunk(self, document: Document, config: ChunkingConfig) -> list[Chunk]:
        content = document.content
        if not content.strip():
            return []

        lines = content.splitlines(keepends=True)
        line_offsets = [0]
        for line in lines:
            line_offsets.append(line_offsets[-1] + len(line))

        boundaries = [b for b in _find_boundaries(lines) if b.start_line >= 0]
        # Keep only top-level (unindented) boundaries — nested defs inside a
        # top-level block are left as part of that block's own content,
        # mirroring ASTChunker's class/method nesting without needing a real
        # parser to tell "top-level" from "nested" any other way.
        top_level = [b for b in boundaries if not re.match(r"^\s", lines[b.start_line])]

        raw_chunks: list[Chunk] = []
        chunk_index = 0
        cursor_line = 0

        def emit(start_line: int, end_line: int, heading_context: list[str]) -> None:
            nonlocal chunk_index
            start_char = line_offsets[start_line]
            end_char = (
                line_offsets[end_line + 1] if end_line + 1 < len(line_offsets) else len(content)
            )
            span = TextSpan(content[start_char:end_char], start_char, end_char)
            if not span.text.strip():
                return
            pieces = (
                [span]
                if count_tokens(span.text) <= config.max_tokens
                else recursive_split(span, config)
            )
            for piece in pieces:
                p_start = content[: piece.start].count("\n") + 1
                p_end = content[: piece.end].count("\n") + 1
                raw_chunks.append(
                    build_chunk(
                        document,
                        strategy=self.strategy_name,
                        chunk_index=chunk_index,
                        content=piece.text,
                        start_line=p_start,
                        end_line=p_end,
                        heading_context=heading_context,
                    )
                )
                chunk_index += 1

        for boundary in top_level:
            if boundary.start_line > cursor_line:
                emit(cursor_line, boundary.start_line - 1, [])
            emit(boundary.start_line, boundary.end_line, [boundary.name])
            cursor_line = boundary.end_line + 1

        if cursor_line < len(lines):
            emit(cursor_line, len(lines) - 1, [])

        return apply_filters_and_dedup(raw_chunks, config)
