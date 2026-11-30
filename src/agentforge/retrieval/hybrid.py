"""Hybrid retrieval via Reciprocal Rank Fusion (RRF), implemented client-side as
a pure function over two ranked result lists — not Qdrant's server-side fusion
query. Deliberate: this exact function is reused unchanged by query
decomposition and multi-hop to merge more than two result sets, and it behaves
identically against the embedded-local Qdrant used in tests and a real server.

RRF formula (Cormack et al., 2009): score(d) = sum over each ranked list R that
contains d of 1 / (rrf_k + rank_in_R(d)), rank 0-indexed. A chunk appearing in
both the dense and sparse lists gets contributions from both.
"""

from __future__ import annotations

from qdrant_client.models import Filter

from agentforge.core.models import RetrievalResult
from agentforge.retrieval.dense import DenseRetriever
from agentforge.retrieval.sparse import SparseRetriever


def reciprocal_rank_fusion(
    ranked_lists: list[list[RetrievalResult]],
    *,
    rrf_k: int,
    strategy: str = "hybrid_rrf",
) -> list[RetrievalResult]:
    """Fuses any number of ranked `RetrievalResult` lists into one, ordered by
    RRF score descending. Results are matched by `chunk_id`; the returned
    result's score fields are merged from whichever list(s) it appeared in
    (first non-None value per field wins, since a given field — e.g.
    dense_score — only ever comes from one of the input lists in practice).
    """

    rrf_scores: dict[str, float] = {}
    merged_by_id: dict[str, RetrievalResult] = {}

    for ranked_list in ranked_lists:
        for rank, result in enumerate(ranked_list):
            rrf_scores[result.chunk_id] = rrf_scores.get(result.chunk_id, 0.0) + 1.0 / (
                rrf_k + rank
            )
            if result.chunk_id not in merged_by_id:
                merged_by_id[result.chunk_id] = result
            else:
                existing = merged_by_id[result.chunk_id]
                merged_by_id[result.chunk_id] = existing.model_copy(
                    update={
                        "dense_score": existing.dense_score
                        if existing.dense_score is not None
                        else result.dense_score,
                        "sparse_score": existing.sparse_score
                        if existing.sparse_score is not None
                        else result.sparse_score,
                    }
                )

    ordered_ids = sorted(rrf_scores, key=lambda cid: rrf_scores[cid], reverse=True)
    return [
        merged_by_id[chunk_id].model_copy(
            update={
                "fused_score": rrf_scores[chunk_id],
                "retrieval_rank": rank,
                "strategy": strategy,
            }
        )
        for rank, chunk_id in enumerate(ordered_ids)
    ]


class HybridRetriever:
    """Combines `DenseRetriever` and `SparseRetriever` via RRF."""

    def __init__(
        self,
        *,
        dense_retriever: DenseRetriever,
        sparse_retriever: SparseRetriever,
        rrf_k: int = 60,
    ) -> None:
        self._dense = dense_retriever
        self._sparse = sparse_retriever
        self._rrf_k = rrf_k

    async def retrieve(
        self,
        query: str,
        k: int | None = None,
        *,
        query_filter: Filter | None = None,
        candidate_pool_size: int | None = None,
    ) -> list[RetrievalResult]:
        pool_size = candidate_pool_size if candidate_pool_size is not None else k
        dense_results = await self._dense.retrieve(query, pool_size, query_filter=query_filter)
        sparse_results = await self._sparse.retrieve(query, pool_size, query_filter=query_filter)
        fused = reciprocal_rank_fusion([dense_results, sparse_results], rrf_k=self._rrf_k)
        return fused[:k] if k is not None else fused
