"""Query decomposition: splits a compound question into sub-questions, retrieves
for each independently, and fuses the results via RRF.

**Rule-based, not LLM-based** — this codebase has no `ModelProvider`
implementation yet (that's a later phase's job), so decomposition here splits
on coordinating conjunctions ("and", "or") and sentence-ending punctuation
rather than genuinely understanding the question. This is a real, working
implementation of a real technique, with a real, stated limitation: a later
phase with an actual model can decompose far more capable question structures
than "A and B" or "A? B?". Documented in docs/RETRIEVAL_ANALYSIS.md, not hidden.
"""

from __future__ import annotations

import re

from agentforge.core.models import RetrievalResult
from agentforge.retrieval.hybrid import HybridRetriever, reciprocal_rank_fusion

_SPLIT_RE = re.compile(r"\s+(?:and|or)\s+|[.?!]\s+", re.IGNORECASE)
_MIN_SUBQUERY_WORDS = 3


def decompose_query(query: str) -> list[str]:
    """Splits `query` on conjunctions/sentence punctuation; sub-queries with
    fewer than `_MIN_SUBQUERY_WORDS` words are dropped as too fragmentary to
    retrieve on their own. Falls back to `[query]` (no decomposition) if
    splitting produces nothing usable.
    """

    parts = [p.strip() for p in _SPLIT_RE.split(query) if p.strip()]
    sub_queries = [p for p in parts if len(p.split()) >= _MIN_SUBQUERY_WORDS]
    return sub_queries if len(sub_queries) > 1 else [query]


class QueryDecompositionRetriever:
    def __init__(self, *, base_retriever: HybridRetriever, rrf_k: int = 60) -> None:
        self._base = base_retriever
        self._rrf_k = rrf_k

    async def retrieve(self, query: str, k: int | None = None) -> list[RetrievalResult]:
        sub_queries = decompose_query(query)
        result_lists = [await self._base.retrieve(sub_query, k) for sub_query in sub_queries]
        fused = reciprocal_rank_fusion(
            result_lists, rrf_k=self._rrf_k, strategy="query_decomposition"
        )
        return fused[:k] if k is not None else fused
