"""Cross-encoder reranking: fetches a wider candidate pool from a base
retriever, scores each (query, content) pair with a real cross-encoder model,
and returns the top-k by that score — not the base retriever's own ranking.
"""

from __future__ import annotations

from agentforge.core.models import RetrievalResult
from agentforge.ingestion.embedding.providers import CrossEncoderReranker
from agentforge.retrieval.config import RetrievalConfig
from agentforge.retrieval.hybrid import HybridRetriever


class CrossEncoderRerankingRetriever:
    def __init__(
        self,
        *,
        base_retriever: HybridRetriever,
        reranker: CrossEncoderReranker,
        config: RetrievalConfig | None = None,
    ) -> None:
        self._base = base_retriever
        self._reranker = reranker
        self._config = config or RetrievalConfig()

    async def retrieve(self, query: str, k: int | None = None) -> list[RetrievalResult]:
        limit = k if k is not None else self._config.k
        candidate_pool_size = limit * self._config.rerank_candidate_multiplier
        candidates = await self._base.retrieve(query, candidate_pool_size)
        if not candidates:
            return []

        scores = await self._reranker.score(query, [c.content for c in candidates])
        order = sorted(range(len(candidates)), key=lambda i: scores[i], reverse=True)

        return [
            candidates[i].model_copy(
                update={"rerank_score": scores[i], "retrieval_rank": rank, "strategy": "reranked"}
            )
            for rank, i in enumerate(order[:limit])
        ]
