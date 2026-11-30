"""Context assembler: selects relevant evidence within a configurable token
budget, drops redundant chunks, and preserves citations back to each
assembled piece's source.

Redundancy is caught two ways: an exact content-hash duplicate (cheap, catches
the common case — the same chunk returned twice by different strategies, or
genuinely duplicated content) and a semantic-similarity check using the chunk's
already-computed dense embedding from the embedding cache (catches
near-duplicate paraphrases) — no re-embedding needed since the cache already
has every indexed chunk's vector.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from agentforge.core.models import RetrievalResult
from agentforge.ingestion.chunking.tokenizer import count_tokens
from agentforge.ingestion.embedding.cache import EmbeddingCache
from agentforge.ingestion.hashing import text_content_hash

_DEFAULT_SEMANTIC_SIMILARITY_THRESHOLD = 0.97


class AssembledEvidence(BaseModel):
    """One piece of evidence selected into the final context, with its
    citation preserved.
    """

    chunk_id: str
    document_id: str
    content: str
    source_location: str
    citation: str
    token_count: int


class AssembledContext(BaseModel):
    evidence: list[AssembledEvidence] = Field(default_factory=list)
    total_tokens: int
    dropped_redundant: int
    dropped_over_budget: int

    def render(self) -> str:
        """Joins evidence into one prompt-ready string, each piece preceded by
        its citation marker.
        """

        return "\n\n".join(f"[{e.citation}]\n{e.content}" for e in self.evidence)


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(dot / (norm_a * norm_b))


class ContextAssembler:
    def __init__(
        self,
        *,
        token_budget: int,
        embedding_cache: EmbeddingCache | None = None,
        dense_model_name: str | None = None,
        semantic_similarity_threshold: float = _DEFAULT_SEMANTIC_SIMILARITY_THRESHOLD,
    ) -> None:
        self._token_budget = token_budget
        self._cache = embedding_cache
        self._dense_model_name = dense_model_name
        self._similarity_threshold = semantic_similarity_threshold

    def assemble(self, results: list[RetrievalResult]) -> AssembledContext:
        """Results are considered in their given order (callers pass already-
        ranked results — e.g. reranked or fused) — first-seen wins on any
        redundancy, and the budget is filled greedily in that order.
        """

        seen_hashes: set[str] = set()
        kept_vectors: list[list[float]] = []
        evidence: list[AssembledEvidence] = []
        total_tokens = 0
        dropped_redundant = 0
        dropped_over_budget = 0

        for result in results:
            content_hash = text_content_hash(result.content)
            if content_hash in seen_hashes:
                dropped_redundant += 1
                continue

            vector = self._vector_for(result)
            if vector is not None and self._is_semantic_duplicate(vector, kept_vectors):
                dropped_redundant += 1
                continue

            token_count = count_tokens(result.content)
            if total_tokens + token_count > self._token_budget:
                dropped_over_budget += 1
                continue

            seen_hashes.add(content_hash)
            if vector is not None:
                kept_vectors.append(vector)
            total_tokens += token_count
            evidence.append(
                AssembledEvidence(
                    chunk_id=result.chunk_id,
                    document_id=result.document_id,
                    content=result.content,
                    source_location=result.source_location,
                    citation=result.source_location,
                    token_count=token_count,
                )
            )

        return AssembledContext(
            evidence=evidence,
            total_tokens=total_tokens,
            dropped_redundant=dropped_redundant,
            dropped_over_budget=dropped_over_budget,
        )

    def _vector_for(self, result: RetrievalResult) -> list[float] | None:
        if self._cache is None or self._dense_model_name is None:
            return None
        return self._cache.get(text_content_hash(result.content), self._dense_model_name)

    def _is_semantic_duplicate(self, vector: list[float], kept_vectors: list[list[float]]) -> bool:
        return any(
            _cosine_similarity(vector, other) >= self._similarity_threshold
            for other in kept_vectors
        )
