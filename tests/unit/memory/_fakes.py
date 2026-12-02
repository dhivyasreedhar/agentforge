"""Shared test-only fakes for `agentforge.memory` — deterministic, no network, no
real embedding model. `FakeSimilarityIndex` structurally satisfies
`embedding_index.SimilarityIndex` (duck-typed, same convention as every other fake
in this project) so semantic/episodic/procedural tests never load a real model.
"""

from __future__ import annotations

from agentforge.core.models import MemoryKind, MemoryRecord
from agentforge.memory.embedding_index import EMBEDDABLE_KINDS
from agentforge.memory.scoring import cosine_similarity

_VOCAB = [
    "cache",
    "cart",
    "null",
    "pointer",
    "timeout",
    "checkout",
    "payment",
    "gateway",
    "config",
    "weather",
    "database",
    "error",
]


def _vector(text: str) -> list[float]:
    lower = text.lower()
    return [float(lower.count(term)) for term in _VOCAB]


class FakeSimilarityIndex:
    def __init__(self) -> None:
        self._vectors: dict[str, list[float]] = {}
        self._kind: dict[str, MemoryKind] = {}
        self._tenant: dict[str, str | None] = {}

    async def index(self, record: MemoryRecord) -> None:
        if record.kind not in EMBEDDABLE_KINDS:
            return
        self._vectors[record.record_id] = _vector(record.content)
        self._kind[record.record_id] = record.kind
        self._tenant[record.record_id] = record.tenant_id

    async def search(
        self, text: str, *, kind: MemoryKind | None, tenant_id: str | None, k: int
    ) -> list[tuple[str, float]]:
        query_vector = _vector(text)
        scored = [
            (record_id, cosine_similarity(query_vector, vector))
            for record_id, vector in self._vectors.items()
            if self._tenant[record_id] == tenant_id
            and (kind is None or self._kind[record_id] == kind)
        ]
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:k]

    async def delete(self, record_id: str) -> None:
        self._vectors.pop(record_id, None)
        self._kind.pop(record_id, None)
        self._tenant.pop(record_id, None)
