from __future__ import annotations

from datetime import UTC, datetime, timedelta

from agentforge.memory.scoring import (
    combined_score,
    content_hash,
    cosine_similarity,
    is_near_duplicate,
    recency_score,
)


def test_content_hash_is_case_and_whitespace_insensitive() -> None:
    assert content_hash("Hello World") == content_hash("  hello world  ")


def test_content_hash_differs_for_different_text() -> None:
    assert content_hash("a") != content_hash("b")


def test_recency_score_is_one_at_zero_age() -> None:
    now = datetime.now(UTC)
    assert recency_score(now, now=now) == 1.0


def test_recency_score_halves_at_half_life() -> None:
    now = datetime.now(UTC)
    updated_at = now - timedelta(seconds=100)
    score = recency_score(updated_at, now=now, half_life_seconds=100)
    assert abs(score - 0.5) < 1e-9


def test_recency_score_decays_toward_zero_for_old_records() -> None:
    now = datetime.now(UTC)
    updated_at = now - timedelta(seconds=10_000)
    assert recency_score(updated_at, now=now, half_life_seconds=100) < 0.01


def test_cosine_similarity_of_identical_vectors_is_one() -> None:
    assert abs(cosine_similarity([1.0, 2.0, 3.0], [1.0, 2.0, 3.0]) - 1.0) < 1e-9


def test_cosine_similarity_of_orthogonal_vectors_is_zero() -> None:
    assert abs(cosine_similarity([1.0, 0.0], [0.0, 1.0])) < 1e-9


def test_cosine_similarity_handles_zero_vector() -> None:
    assert cosine_similarity([0.0, 0.0], [1.0, 2.0]) == 0.0


def test_combined_score_weights_relevance_and_recency() -> None:
    score = combined_score(relevance=1.0, recency=0.0, relevance_weight=0.7, recency_weight=0.3)
    assert abs(score - 0.7) < 1e-9


def test_is_near_duplicate_detects_above_threshold() -> None:
    assert is_near_duplicate([1.0, 0.0], [[1.0, 0.0001]], threshold=0.97) is True


def test_is_near_duplicate_false_when_below_threshold() -> None:
    assert is_near_duplicate([1.0, 0.0], [[0.0, 1.0]], threshold=0.97) is False
