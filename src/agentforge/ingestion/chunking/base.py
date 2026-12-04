"""The `Chunker` protocol every strategy implements, plus shared helpers used by
more than one strategy: building a `Chunk`, and applying the configured
deduplication/content filtering to a strategy's raw output.
"""

from __future__ import annotations

import bisect
import re
from typing import NamedTuple, Protocol, runtime_checkable

from agentforge.core.models import Chunk, ChunkingStrategy, ChunkMetadata, Document
from agentforge.ingestion.chunking.config import ChunkingConfig
from agentforge.ingestion.chunking.tokenizer import count_tokens, decode, encode
from agentforge.ingestion.hashing import Deduplicator, chunk_id_for, text_content_hash

_FENCE_RE = re.compile(r"```.*?```", re.DOTALL)
_DEFAULT_SEPARATORS = ["\n\n\n", "\n\n", "\n", ". ", " "]


class TextSpan(NamedTuple):
    """A slice of some document's content, tracked by absolute character
    offset so a chunk's `source_location` line range is always derived from
    real positions in the original text, never re-guessed by substring search.
    """

    text: str
    start: int
    end: int


@runtime_checkable
class Chunker(Protocol):
    """A chunking strategy. `strategy_name` identifies it in `ChunkMetadata`;
    `supports(document)` lets the registry pick applicable strategies for the
    "compare every applicable strategy" mode.
    """

    strategy_name: ChunkingStrategy

    def supports(self, document: Document) -> bool: ...

    def chunk(self, document: Document, config: ChunkingConfig) -> list[Chunk]: ...


def build_chunk(
    document: Document,
    *,
    strategy: ChunkingStrategy,
    chunk_index: int,
    content: str,
    start_line: int,
    end_line: int,
    heading_context: list[str] | None = None,
    parent_chunk_id: str | None = None,
) -> Chunk:
    """Constructs a `Chunk` with every field this subsystem's design calls
    for explicitly: stable id, parent document id, source location (document URI +
    line range), source revision, heading/symbol context, content, token count,
    chunk index, content hash, and the parent-child relationship field.
    """

    chunk_id = chunk_id_for(document.document_id, strategy, chunk_index)
    source_location = f"{document.metadata.source_uri}#L{start_line}-L{end_line}"
    metadata = ChunkMetadata(
        parent_document_id=document.document_id,
        source_location=source_location,
        source_revision=document.metadata.source_revision,
        heading_context=heading_context or [],
        token_count=count_tokens(content),
        chunk_index=chunk_index,
        content_hash=text_content_hash(content),
        parent_chunk_id=parent_chunk_id,
        strategy=strategy,
        document_type=document.metadata.document_type,
    )
    return Chunk(chunk_id=chunk_id, metadata=metadata, content=content)


def line_start_offsets(text: str) -> list[int]:
    """Character offset at which each line (1-indexed) starts, for translating
    a character range back into a `start_line`/`end_line` pair.
    """

    offsets = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            offsets.append(i + 1)
    return offsets


def line_range_for_offset(
    line_starts: list[int], start_char: int, end_char: int
) -> tuple[int, int]:
    start_line = bisect.bisect_right(line_starts, start_char)
    end_line = bisect.bisect_right(line_starts, max(end_char - 1, start_char))
    return start_line, max(start_line, end_line)


def protected_spans(span: TextSpan) -> list[tuple[TextSpan, bool]]:
    """Splits one span into (sub-span, is_code_block) pieces. A fenced code
    block (```...```) is never split by the separator cascade below — this is
    the structural mechanism that preserves code blocks and configuration
    examples intact, rather than relying on separators happening to avoid them.
    """

    result: list[tuple[TextSpan, bool]] = []
    cursor = span.start
    for match in _FENCE_RE.finditer(span.text):
        match_start = span.start + match.start()
        match_end = span.start + match.end()
        if match_start > cursor:
            result.append(
                (
                    TextSpan(span.text[cursor - span.start : match.start()], cursor, match_start),
                    False,
                )
            )
        result.append((TextSpan(match.group(), match_start, match_end), True))
        cursor = match_end
    if cursor < span.end:
        result.append((TextSpan(span.text[cursor - span.start :], cursor, span.end), False))
    return result or [(span, False)]


def hard_split_by_tokens(span: TextSpan, target_tokens: int, overlap_tokens: int) -> list[TextSpan]:
    """Last-resort token-window splitting of a single span that's too large to
    keep atomic even as a protected (e.g. code-block) unit — the same
    algorithm `FixedTokenChunker` uses, reused here so an oversized section/
    code-block doesn't just silently stay oversized.
    """

    tokens = encode(span.text)
    if not tokens:
        return []
    step = max(1, target_tokens - overlap_tokens)
    pieces: list[TextSpan] = []
    start = 0
    while start < len(tokens):
        end = min(start + target_tokens, len(tokens))
        text = decode(tokens[start:end])
        char_start = span.start + len(decode(tokens[:start]))
        pieces.append(TextSpan(text, char_start, char_start + len(text)))
        if end == len(tokens):
            break
        start += step
    return pieces


def _split_on_separator(span: TextSpan, separator: str) -> list[TextSpan]:
    pieces: list[TextSpan] = []
    cursor = span.start
    for part in span.text.split(separator):
        part_with_sep = part + separator
        end = cursor + len(part_with_sep)
        pieces.append(TextSpan(part_with_sep, cursor, min(end, span.end)))
        cursor = end
    if pieces:
        last = pieces[-1]
        trimmed_text = last.text[: -len(separator)] if separator else last.text
        pieces[-1] = TextSpan(trimmed_text, last.start, last.start + len(trimmed_text))
    return [p for p in pieces if p.text]


def _recursive_split_atomic(
    span: TextSpan, separators: list[str], target_tokens: int
) -> list[TextSpan]:
    """Pure cascading-separator splitting of one non-code span into pieces at
    or under `target_tokens` — no merging yet, that happens in `recursive_split`.
    """

    if count_tokens(span.text) <= target_tokens or not span.text.strip():
        return [span] if span.text else []
    if not separators:
        return [span]
    separator, *rest = separators
    sub_spans = _split_on_separator(span, separator)
    if len(sub_spans) <= 1:
        return _recursive_split_atomic(span, rest, target_tokens)
    result: list[TextSpan] = []
    for sub in sub_spans:
        if count_tokens(sub.text) <= target_tokens:
            result.append(sub)
        else:
            result.extend(_recursive_split_atomic(sub, rest, target_tokens))
    return result


def _tail_tokens(text: str, n: int) -> str:
    if n <= 0:
        return ""
    tokens = encode(text)
    return decode(tokens[-n:]) if tokens else ""


def recursive_split(
    span: TextSpan,
    config: ChunkingConfig,
    *,
    separators: list[str] | None = None,
) -> list[TextSpan]:
    """The shared recursive structure-aware splitter: protects fenced code
    blocks as atomic units, cascades through separators for everything else,
    then greedily merges adjacent small pieces up to `target_tokens` (with
    `overlap_tokens` of repeat at merge boundaries), and hard-splits by tokens
    anything that still exceeds `max_tokens` even as a single atomic unit.
    Used directly by `RecursiveChunker` on a whole document, and by
    `HeadingAwareChunker`/`ParentChildChunker` to split an over-budget section.
    """

    separators = separators if separators is not None else _DEFAULT_SEPARATORS
    atomic_pieces: list[TextSpan] = []
    for sub_span, is_code in protected_spans(span):
        if not sub_span.text:
            continue
        if is_code or count_tokens(sub_span.text) <= config.target_tokens:
            atomic_pieces.append(sub_span)
        else:
            atomic_pieces.extend(
                _recursive_split_atomic(sub_span, separators, config.target_tokens)
            )

    merged: list[TextSpan] = []
    current_text = ""
    current_start: int | None = None
    current_end: int | None = None

    def flush() -> None:
        if current_start is not None and current_end is not None and current_text.strip():
            merged.append(TextSpan(current_text, current_start, current_end))

    for piece in atomic_pieces:
        piece_tokens = count_tokens(piece.text)
        if piece_tokens > config.max_tokens:
            flush()
            merged.extend(hard_split_by_tokens(piece, config.max_tokens, config.overlap_tokens))
            current_text, current_start, current_end = "", None, None
            continue

        combined_tokens = count_tokens(current_text + piece.text)
        if current_start is None or combined_tokens <= config.target_tokens:
            current_text += piece.text
            current_start = piece.start if current_start is None else current_start
            current_end = piece.end
        else:
            flush()
            overlap_text = _tail_tokens(current_text, config.overlap_tokens)
            current_text = overlap_text + piece.text
            current_start = piece.start - len(overlap_text) if overlap_text else piece.start
            current_end = piece.end
    flush()
    return merged


def apply_filters_and_dedup(
    chunks: list[Chunk], config: ChunkingConfig, dedup: Deduplicator | None = None
) -> list[Chunk]:
    """Content filtering (min token count, junk patterns) then, if configured,
    deduplication (drop every chunk after the first with a given content hash).
    Re-indexes `chunk_index` and chunk ids afterward so dropped chunks don't
    leave gaps — a chunk's index always reflects its position in the final,
    filtered output.
    """

    exclude_res = [re.compile(p) for p in config.exclude_patterns]
    kept: list[Chunk] = []
    for chunk in chunks:
        stripped = chunk.content.strip()
        if chunk.metadata.token_count < config.min_tokens:
            continue
        if any(pattern.fullmatch(stripped) for pattern in exclude_res):
            continue
        kept.append(chunk)

    if config.deduplicate:
        local_dedup = dedup if dedup is not None else Deduplicator()
        deduped: list[Chunk] = []
        for chunk in kept:
            if local_dedup.check(chunk.metadata.content_hash, chunk.chunk_id) is None:
                deduped.append(chunk)
        kept = deduped

    # Re-index so dropped chunks leave no gaps, and remap parent_chunk_id
    # references to the new ids — an orphaned child (its parent got filtered
    # or deduplicated away) is promoted to top-level (parent_chunk_id=None)
    # rather than left pointing at an id that no longer exists in the output.
    old_to_new_id = {
        old.chunk_id: chunk_id_for(old.metadata.parent_document_id, old.metadata.strategy, i)
        for i, old in enumerate(kept)
    }
    reindexed: list[Chunk] = []
    for new_index, chunk in enumerate(kept):
        old_parent_id = chunk.metadata.parent_chunk_id
        new_parent_id = old_to_new_id.get(old_parent_id) if old_parent_id else None
        reindexed.append(
            chunk.model_copy(
                update={
                    "chunk_id": old_to_new_id[chunk.chunk_id],
                    "metadata": chunk.metadata.model_copy(
                        update={"chunk_index": new_index, "parent_chunk_id": new_parent_id}
                    ),
                }
            )
        )

    return reindexed
