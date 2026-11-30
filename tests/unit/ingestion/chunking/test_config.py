from __future__ import annotations

import re

from agentforge.ingestion.chunking.config import ChunkingConfig


def test_defaults_are_sane() -> None:
    config = ChunkingConfig()
    assert config.target_tokens > 0
    assert config.overlap_tokens < config.target_tokens
    assert config.min_tokens < config.target_tokens
    assert config.max_tokens >= config.target_tokens
    assert config.deduplicate is True


def test_exclude_patterns_default_matches_separator_lines() -> None:
    config = ChunkingConfig()
    pattern = re.compile(config.exclude_patterns[0])
    assert pattern.fullmatch("---")
    assert pattern.fullmatch("====")
    assert not pattern.fullmatch("real content")


def test_overrides_apply() -> None:
    config = ChunkingConfig(target_tokens=100, overlap_tokens=10, deduplicate=False)
    assert config.target_tokens == 100
    assert config.overlap_tokens == 10
    assert config.deduplicate is False
