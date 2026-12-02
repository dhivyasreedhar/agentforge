"""Recency and relevance scoring for semantic/episodic/procedural retrieval, and
near-duplicate detection. The duplicate check is the same two-tier approach
`retrieval.context_assembler`'s `_is_semantic_duplicate` uses (exact content-hash,
then cosine similarity over embeddings) — independently reimplemented here rather
than imported, since `memory` depends only on `core`, never on `retrieval`'s concrete
module.
"""

from __future__ import annotations

import hashlib
import math
from datetime import datetime

_DEFAULT_RECENCY_HALF_LIFE_SECONDS = 7 * 24 * 3600.0
_DEFAULT_NEAR_DUPLICATE_THRESHOLD = 0.97


def content_hash(text: str) -> str:
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()


def recency_score(
    updated_at: datetime,
    *,
    now: datetime,
    half_life_seconds: float = _DEFAULT_RECENCY_HALF_LIFE_SECONDS,
) -> float:
    """Exponential decay by age: `1.0` for a record updated right now, `0.5` after
    one `half_life_seconds`, approaching `0.0` as a record ages further.
    """

    age_seconds = max(0.0, (now - updated_at).total_seconds())
    return math.exp(-math.log(2) * age_seconds / half_life_seconds)


def cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(dot / (norm_a * norm_b))


def combined_score(
    *, relevance: float, recency: float, relevance_weight: float = 0.7, recency_weight: float = 0.3
) -> float:
    return relevance_weight * relevance + recency_weight * recency


def is_near_duplicate(
    vector: list[float],
    kept_vectors: list[list[float]],
    *,
    threshold: float = _DEFAULT_NEAR_DUPLICATE_THRESHOLD,
) -> bool:
    return any(cosine_similarity(vector, other) >= threshold for other in kept_vectors)
