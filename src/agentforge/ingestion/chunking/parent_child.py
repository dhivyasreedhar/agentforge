"""Parent-child hierarchical chunking: two levels. A **parent** is a natural
large context unit — a heading section for markdown/HTML, a top-level
function/class for Python — emitted as its own `Chunk` with `parent_chunk_id
= None`. Its **children** are that parent's content, recursively split down
to `child_target_tokens`, each carrying `parent_chunk_id` pointing at the
parent. This is the standard "parent-document retrieval" shape: children are
what a retriever searches over; a parent is what gets returned for context.

Scope: markdown/HTML (via `heading_aware`'s section boundaries) and Python
source (via a focused `ast` walk here). Not extended to heuristic-boundary
languages this phase — the real corpus's only non-Python code is one small
Ruby file, not a case where hierarchical retrieval pays for the complexity;
`HeuristicCodeChunker`'s boundaries could be reused the same way later.
"""

from __future__ import annotations

import ast

from agentforge.core.models import Chunk, ChunkingStrategy, Document
from agentforge.ingestion.chunking.base import (
    TextSpan,
    apply_filters_and_dedup,
    build_chunk,
    recursive_split,
)
from agentforge.ingestion.chunking.code_ast import _end_line, _node_span
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.heading_aware import _sections
from agentforge.ingestion.chunking.tokenizer import count_tokens


def _markdown_parent_spans(content: str) -> list[tuple[TextSpan, list[str]]]:
    return [
        (TextSpan(content[s.start : s.end], s.start, s.end), s.breadcrumb)
        for s in _sections(content)
    ]


def _python_parent_spans(content: str) -> list[tuple[TextSpan, list[str]]]:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return [(TextSpan(content, 0, len(content)), [])]

    source_lines = content.splitlines(keepends=True)
    spans: list[tuple[TextSpan, list[str]]] = []
    cursor_line = 0  # 0-indexed

    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.lineno - 1 > cursor_line:
                gap_start = sum(len(line) for line in source_lines[:cursor_line])
                gap_end = sum(len(line) for line in source_lines[: node.lineno - 1])
                gap_text = content[gap_start:gap_end]
                if gap_text.strip():
                    spans.append((TextSpan(gap_text, gap_start, gap_end), []))
            spans.append((_node_span(source_lines, node), [node.name]))
            cursor_line = _end_line(node)

    if cursor_line < len(source_lines):
        tail_start = sum(len(line) for line in source_lines[:cursor_line])
        tail_text = content[tail_start:]
        if tail_text.strip():
            spans.append((TextSpan(tail_text, tail_start, len(content)), []))
    return spans


class ParentChildChunker:
    strategy_name: ChunkingStrategy = "parent_child"

    def supports(self, document: Document) -> bool:
        if document.metadata.document_type in ("markdown", "html"):
            return True
        return (
            document.metadata.document_type == "source_code"
            and document.metadata.language == "python"
        )

    def chunk(self, document: Document, config: ChunkingConfig) -> list[Chunk]:
        content = document.content
        if not content.strip():
            return []

        if document.metadata.document_type in ("markdown", "html"):
            parent_spans = _markdown_parent_spans(content)
        else:
            parent_spans = _python_parent_spans(content)

        raw_chunks: list[Chunk] = []
        chunk_index = 0
        child_config = config.model_copy(
            update={"target_tokens": config.child_target_tokens, "max_tokens": config.max_tokens}
        )

        for span, heading_context in parent_spans:
            if not span.text.strip():
                continue

            parent_chunk = build_chunk(
                document,
                strategy=self.strategy_name,
                chunk_index=chunk_index,
                content=span.text,
                start_line=content[: span.start].count("\n") + 1,
                end_line=content[: span.end].count("\n") + 1,
                heading_context=heading_context,
            )
            raw_chunks.append(parent_chunk)
            parent_index = chunk_index
            chunk_index += 1

            if count_tokens(span.text) <= config.child_target_tokens:
                continue  # the parent is already small — no separate children needed

            for child_piece in recursive_split(span, child_config):
                raw_chunks.append(
                    build_chunk(
                        document,
                        strategy=self.strategy_name,
                        chunk_index=chunk_index,
                        content=child_piece.text,
                        start_line=content[: child_piece.start].count("\n") + 1,
                        end_line=content[: child_piece.end].count("\n") + 1,
                        heading_context=heading_context,
                        parent_chunk_id=raw_chunks[parent_index].chunk_id,
                    )
                )
                chunk_index += 1

        return apply_filters_and_dedup(raw_chunks, config)
