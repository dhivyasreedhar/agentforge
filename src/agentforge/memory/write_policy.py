"""`MemoryWritePolicy` — the direct answer to "do not automatically treat unverified
model outputs as persistent facts." Every `SemanticMemory.write_fact()`/
`ProceduralMemory.write_workflow()` call routes through `validate()` before the
record ever reaches a `MemoryStore`. A candidate with no `source_refs` (no tool call,
no retrieval result, nothing real backing it — just a model's bare assertion) or with
`confidence` below threshold is rejected outright, not filtered later or written with
a low score: `MemoryWriteRejectedError` is raised at the boundary.

`working`/`session`/`episodic` writes don't go through this policy — they record
*what happened* (a task's own real history, or its own scratch state), not an
asserted claim about the world, so there's nothing to verify against evidence.
"""

from __future__ import annotations

from agentforge.core.errors import MemoryWriteRejectedError
from agentforge.core.models import MemoryRecord

_GATED_KINDS = frozenset({"semantic", "procedural"})


class MemoryWritePolicy:
    def __init__(self, *, min_confidence: float = 0.6) -> None:
        self._min_confidence = min_confidence

    def validate(self, record: MemoryRecord) -> None:
        if record.kind not in _GATED_KINDS:
            return
        if not record.source_refs:
            raise MemoryWriteRejectedError(
                f"rejected {record.kind} write {record.record_id!r}: no source_refs — "
                "a model's bare assertion is never promoted to a persistent fact "
                "without real evidence backing it"
            )
        if record.confidence < self._min_confidence:
            raise MemoryWriteRejectedError(
                f"rejected {record.kind} write {record.record_id!r}: confidence "
                f"{record.confidence} is below the required {self._min_confidence}"
            )
