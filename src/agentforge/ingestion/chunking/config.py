"""Configurable chunk sizes, overlap, deduplication, and content filtering."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ChunkingConfig(BaseModel):
    """Shared knobs across every chunking strategy. Not every field is used by
    every strategy (e.g. `parent_target_tokens` only matters to
    `ParentChildChunker`) — unused fields are simply ignored by strategies that
    don't need them, rather than each strategy defining its own config type.
    """

    target_tokens: int = Field(default=400, ge=1)
    """The size a chunk should aim for. A soft target for structure-aware
    strategies (a whole function or section may end up smaller or larger); a
    hard target for `FixedTokenChunker`.
    """
    overlap_tokens: int = Field(default=40, ge=0)
    """How many trailing tokens of one chunk are repeated at the start of the
    next — used by `FixedTokenChunker` and `RecursiveChunker`'s token-window
    fallback. Structure-aware boundaries (a function, a heading section) are
    never overlapped; overlap only applies where we're cutting blindly.
    """
    min_tokens: int = Field(default=10, ge=0)
    """Chunks smaller than this (after stripping) are dropped — content
    filtering's main knob, catches near-empty fragments."""
    max_tokens: int = Field(default=2000, ge=1)
    """A hard ceiling: any chunk over this, regardless of strategy, is force-
    split by `FixedTokenChunker` as a last resort (protects against a single
    pathological function/section that would otherwise never be divided)."""
    parent_target_tokens: int = Field(default=1200, ge=1)
    """`ParentChildChunker` only: target size for parent chunks."""
    child_target_tokens: int = Field(default=300, ge=1)
    """`ParentChildChunker` only: target size for child chunks within a parent."""
    deduplicate: bool = True
    """Drop chunks whose content hash was already seen earlier in the same run
    (keeps the first occurrence only)."""
    exclude_patterns: list[str] = Field(
        default_factory=lambda: [r"[-=_*#]{3,}"],
    )
    """Regex patterns; a chunk whose stripped content fullmatches any pattern is
    dropped as junk. Defaults to one pattern (a pure separator line, e.g. a
    markdown horizontal rule or an ASCII `====` divider) — purely-whitespace
    chunks are already caught by `min_tokens` without needing a pattern."""
