"""Shared test-only fakes for the embedding/retrieval subsystem — deterministic,
no network, no real models, used by both `tests/unit/ingestion/embedding/` and
`tests/unit/retrieval/`. Never shipped as real implementations (see
docs/ARCHITECTURE.md Section 9's unit-test convention).

Each fake embeds "meaning" as simple bag-of-words counts over a fixed small
vocabulary — enough for a test to assert that a query about "kubernetes pod"
scores closer to a document containing those words than one about unrelated
terms, without needing a real model.
"""

from __future__ import annotations

import re
from collections import Counter

from agentforge.ingestion.embedding.providers import SparseVector

_VOCAB = [
    "python",
    "error",
    "kubernetes",
    "pod",
    "database",
    "timeout",
    "sampling",
    "trace",
    "docker",
    "namespace",
]


def _bag_of_words_vector(text: str) -> list[float]:
    lower = text.lower()
    return [float(lower.count(term)) for term in _VOCAB]


class FakeDenseEmbeddingProvider:
    model_name = "fake-dense"
    dimensions = len(_VOCAB)

    def __init__(self) -> None:
        self.embed_documents_call_count = 0

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.embed_documents_call_count += 1
        return [_bag_of_words_vector(t) or [0.0] * self.dimensions for t in texts]

    async def embed_query(self, text: str) -> list[float]:
        [vector] = await self.embed_documents([text])
        return vector


class FakeSparseEmbeddingProvider:
    model_name = "fake-sparse"

    async def embed_documents(self, texts: list[str]) -> list[SparseVector]:
        vectors = []
        for text in texts:
            words = re.findall(r"\w+", text.lower())
            counts = Counter(words)
            indices = [abs(hash(w)) % 10_000 for w in counts]
            values = [float(c) for c in counts.values()]
            vectors.append(SparseVector(indices=indices or [0], values=values or [0.0]))
        return vectors

    async def embed_query(self, text: str) -> SparseVector:
        [vector] = await self.embed_documents([text])
        return vector


class FakeCrossEncoderReranker:
    model_name = "fake-reranker"

    async def score(self, query: str, documents: list[str]) -> list[float]:
        query_words = set(query.lower().split())
        return [float(len(query_words & set(doc.lower().split()))) for doc in documents]
