"""AST-aware source code chunking — Python only, via the stdlib `ast` module
(zero new dependency). One chunk per top-level function; for a class, the
whole class is one chunk if it fits `target_tokens`, otherwise the class
preamble (docstring + class-level assignments) and each method become
separate chunks, all carrying the qualified symbol name as `heading_context`.
Module-level code (imports, constants, a module docstring) between symbols is
its own chunk too — nothing is dropped.

"AST-aware... where supported": Python is the one language the chunking
subsystem gives a real AST chunker. Every other ingested language falls back
to `code_heuristic.HeuristicCodeChunker` — labeled as a heuristic, not AST, in
its own module docstring. A genuinely multi-language AST chunker would mean
tree-sitter, named as a deferred improvement in docs/CHUNKING_ANALYSIS.md, not
built here.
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
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.tokenizer import count_tokens

_PARSE_ERROR_CONTEXT = ["<ast_parse_failed_fallback_to_recursive_split>"]

_DefNode = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


def _end_line(node: _DefNode) -> int:
    """`end_lineno` is typed as optional in typeshed, but is always set for
    any node produced by `ast.parse` on real source text — this just gives
    mypy a single, honest place to see that assumption instead of an `ignore`
    comment scattered at every call site.
    """

    return node.end_lineno if node.end_lineno is not None else node.lineno


def _node_span(source_lines: list[str], node: _DefNode) -> TextSpan:
    start_line = node.lineno
    end_line = _end_line(node)
    start_char = sum(len(line) for line in source_lines[: start_line - 1])
    end_char = sum(len(line) for line in source_lines[:end_line])
    text = "".join(source_lines[start_line - 1 : end_line])
    return TextSpan(text, start_char, end_char)


class ASTChunker:
    strategy_name: ChunkingStrategy = "ast_code"

    def supports(self, document: Document) -> bool:
        return (
            document.metadata.document_type == "source_code"
            and document.metadata.language == "python"
        )

    def chunk(self, document: Document, config: ChunkingConfig) -> list[Chunk]:
        content = document.content
        if not content.strip():
            return []

        try:
            tree = ast.parse(content)
        except SyntaxError:
            pieces = recursive_split(TextSpan(content, 0, len(content)), config)
            fallback_chunks = [
                build_chunk(
                    document,
                    strategy=self.strategy_name,
                    chunk_index=i,
                    content=piece.text,
                    start_line=0,
                    end_line=0,
                    heading_context=_PARSE_ERROR_CONTEXT,
                )
                for i, piece in enumerate(pieces)
            ]
            return apply_filters_and_dedup(fallback_chunks, config)

        source_lines = content.splitlines(keepends=True)
        raw_chunks: list[Chunk] = []
        chunk_index = 0
        last_consumed_line = 0  # 0-indexed count of lines already emitted

        def emit(text_span: TextSpan, heading_context: list[str]) -> None:
            nonlocal chunk_index
            if not text_span.text.strip():
                return
            if count_tokens(text_span.text) <= config.max_tokens:
                sub_pieces = [text_span]
            else:
                sub_pieces = recursive_split(text_span, config)
            for piece in sub_pieces:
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

        def flush_gap(up_to_line: int) -> None:
            nonlocal last_consumed_line
            if up_to_line > last_consumed_line:
                gap_text = "".join(source_lines[last_consumed_line:up_to_line])
                gap_start = sum(len(line) for line in source_lines[:last_consumed_line])
                gap_end = sum(len(line) for line in source_lines[:up_to_line])
                emit(TextSpan(gap_text, gap_start, gap_end), [])
            last_consumed_line = up_to_line

        for node in tree.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                flush_gap(node.lineno - 1)
                emit(_node_span(source_lines, node), [node.name])
                last_consumed_line = _end_line(node)
            elif isinstance(node, ast.ClassDef):
                flush_gap(node.lineno - 1)
                class_span = _node_span(source_lines, node)
                if count_tokens(class_span.text) <= config.target_tokens:
                    emit(class_span, [node.name])
                else:
                    methods = [
                        n
                        for n in node.body
                        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
                    ]
                    first_method_line = methods[0].lineno if methods else _end_line(node) + 1
                    preamble_text = "".join(source_lines[node.lineno - 1 : first_method_line - 1])
                    preamble_start = sum(len(line) for line in source_lines[: node.lineno - 1])
                    preamble_end = sum(len(line) for line in source_lines[: first_method_line - 1])
                    emit(TextSpan(preamble_text, preamble_start, preamble_end), [node.name])
                    for method in methods:
                        emit(_node_span(source_lines, method), [node.name, method.name])
                last_consumed_line = _end_line(node)

        flush_gap(len(source_lines))
        return apply_filters_and_dedup(raw_chunks, config)
