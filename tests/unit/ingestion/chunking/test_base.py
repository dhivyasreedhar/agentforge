from __future__ import annotations

from agentforge.ingestion.chunking.base import (
    TextSpan,
    hard_split_by_tokens,
    line_range_for_offset,
    line_start_offsets,
    protected_spans,
    recursive_split,
)
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.tokenizer import count_tokens


def test_line_start_offsets_and_range() -> None:
    text = "line one\nline two\nline three"
    starts = line_start_offsets(text)
    assert starts == [0, 9, 18]
    assert line_range_for_offset(starts, 0, 8) == (1, 1)
    assert line_range_for_offset(starts, 9, 17) == (2, 2)
    assert line_range_for_offset(starts, 0, 17) == (1, 2)


def test_protected_spans_isolates_fenced_code_block() -> None:
    text = "before\n```\ncode here\n```\nafter"
    spans = protected_spans(TextSpan(text, 0, len(text)))
    is_code_flags = [is_code for _, is_code in spans]
    assert True in is_code_flags
    code_span = next(s for s, is_code in spans if is_code)
    assert code_span.text == "```\ncode here\n```"


def test_protected_spans_with_no_code_block_returns_whole_text() -> None:
    text = "just plain text, no fences"
    spans = protected_spans(TextSpan(text, 0, len(text)))
    assert len(spans) == 1
    assert spans[0][1] is False
    assert spans[0][0].text == text


def test_recursive_split_empty_text_returns_nothing() -> None:
    span = TextSpan("", 0, 0)
    assert recursive_split(span, ChunkingConfig()) == []


def test_recursive_split_small_text_is_single_chunk() -> None:
    text = "short text"
    span = TextSpan(text, 0, len(text))
    pieces = recursive_split(span, ChunkingConfig(target_tokens=400))
    assert len(pieces) == 1
    assert pieces[0].text == text


def test_recursive_split_respects_max_tokens_even_for_one_giant_word() -> None:
    # a single "word" with no separators at all — forces the hard-split fallback
    text = "x" * 20000
    span = TextSpan(text, 0, len(text))
    config = ChunkingConfig(target_tokens=50, max_tokens=50, overlap_tokens=0)
    pieces = recursive_split(span, config)
    assert len(pieces) > 1
    for piece in pieces:
        assert count_tokens(piece.text) <= config.max_tokens


def test_recursive_split_offsets_always_match_original_text() -> None:
    text = "Paragraph one.\n\nParagraph two is a bit longer than one.\n\nParagraph three."
    span = TextSpan(text, 0, len(text))
    pieces = recursive_split(
        span, ChunkingConfig(target_tokens=5, overlap_tokens=1, max_tokens=200)
    )
    for piece in pieces:
        assert text[piece.start : piece.end] == piece.text


def test_hard_split_by_tokens_covers_whole_input() -> None:
    text = "word " * 200
    span = TextSpan(text, 0, len(text))
    pieces = hard_split_by_tokens(span, target_tokens=20, overlap_tokens=0)
    assert len(pieces) > 1
    reconstructed = "".join(p.text for p in pieces)
    assert reconstructed == text


def test_hard_split_by_tokens_empty_text_returns_nothing() -> None:
    assert hard_split_by_tokens(TextSpan("", 0, 0), target_tokens=10, overlap_tokens=0) == []
