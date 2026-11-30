"""Configurable retrieval knobs: result count, timeouts, RRF constant, reranking
and multi-hop bounds.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class RetrievalConfig(BaseModel):
    k: int = Field(default=10, ge=1)
    """How many results a retriever returns."""
    timeout_seconds: float = Field(default=10.0, gt=0)
    """Every retriever wraps its Qdrant call in this timeout — see
    `core.errors.RetrievalTimeoutError`."""
    rrf_k: int = Field(default=60, ge=1)
    """Reciprocal Rank Fusion's smoothing constant — 60 is the standard default
    from the original RRF paper; lower values weight top ranks more heavily."""
    rerank_candidate_multiplier: int = Field(default=4, ge=1)
    """Reranking fetches `k * rerank_candidate_multiplier` candidates from the
    base retriever before cross-encoder scoring and truncating back to `k` —
    reranking needs a wider candidate pool than it returns."""
    max_hops: int = Field(default=2, ge=1, le=5)
    """Multi-hop retrieval's bound — never unbounded."""
    hop_follow_up_terms: int = Field(default=3, ge=1)
    """How many follow-up terms a multi-hop retriever extracts from one hop's
    top results to build the next hop's query."""
