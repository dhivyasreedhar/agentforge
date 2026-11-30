"""Bounded multi-hop retrieval: runs an initial retrieval, extracts follow-up
terms from the top results, retrieves again using those terms, and fuses all
hops' results via RRF. Bounded by `RetrievalConfig.max_hops` — never unbounded.

**Rule-based follow-up term extraction, not LLM-based** — same honest
limitation as `query_decomposition.py`: no `ModelProvider` exists yet in this
codebase. Follow-up terms are the most frequent capitalized words / code-like
identifiers in hop N's results that weren't already in the query, which is a
real (if simple) signal for "what new entity did this hop surface that's worth
following up on" — not a substitute for a model genuinely reasoning about what
to look up next.
"""

from __future__ import annotations

import re
from collections import Counter

from agentforge.core.models import RetrievalResult
from agentforge.retrieval.config import RetrievalConfig
from agentforge.retrieval.hybrid import HybridRetriever, reciprocal_rank_fusion

_TERM_RE = re.compile(r"\b[A-Z][a-zA-Z0-9]{2,}\b|\b[a-z]+(?:_[a-z]+)+\b")


def extract_follow_up_terms(results: list[RetrievalResult], query: str, n: int) -> list[str]:
    """Candidate terms: capitalized words (likely proper nouns/class names) and
    snake_case identifiers, counted across `results`' content, excluding ones
    already present in `query`. Returns the top `n` by frequency.
    """

    query_words = {w.lower() for w in query.split()}
    counts = Counter[str]()
    for result in results:
        for match in _TERM_RE.findall(result.content):
            if match.lower() not in query_words:
                counts[match] += 1
    return [term for term, _ in counts.most_common(n)]


class MultiHopRetriever:
    def __init__(
        self,
        *,
        base_retriever: HybridRetriever,
        config: RetrievalConfig | None = None,
    ) -> None:
        self._base = base_retriever
        self._config = config or RetrievalConfig()

    async def retrieve(self, query: str, k: int | None = None) -> list[RetrievalResult]:
        limit = k if k is not None else self._config.k
        hop_results: list[list[RetrievalResult]] = []

        current_query = query
        for hop in range(self._config.max_hops):
            results = await self._base.retrieve(current_query, limit)
            hop_results.append(
                [r.model_copy(update={"hop": hop, "strategy": "multi_hop"}) for r in results]
            )

            if hop + 1 >= self._config.max_hops:
                break
            follow_up_terms = extract_follow_up_terms(
                results, query, self._config.hop_follow_up_terms
            )
            if not follow_up_terms:
                break
            current_query = f"{query} {' '.join(follow_up_terms)}"

        fused = reciprocal_rank_fusion(hop_results, rrf_k=self._config.rrf_k, strategy="multi_hop")
        return fused[:limit] if limit is not None else fused
