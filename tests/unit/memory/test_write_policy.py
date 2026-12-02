from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agentforge.core.errors import MemoryWriteRejectedError
from agentforge.core.models import MemoryRecord
from agentforge.memory.write_policy import MemoryWritePolicy


def _record(**overrides: object) -> MemoryRecord:
    now = datetime.now(UTC)
    defaults: dict[str, object] = {
        "record_id": "r1",
        "kind": "semantic",
        "content": "a fact",
        "source_refs": ["tool:search"],
        "confidence": 0.9,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return MemoryRecord(**defaults)  # type: ignore[arg-type]


def test_validate_accepts_a_well_grounded_semantic_record() -> None:
    policy = MemoryWritePolicy()
    policy.validate(_record())  # must not raise


def test_validate_rejects_a_record_with_no_source_refs() -> None:
    policy = MemoryWritePolicy()
    with pytest.raises(MemoryWriteRejectedError, match="no source_refs"):
        policy.validate(_record(source_refs=[]))


def test_validate_rejects_low_confidence() -> None:
    policy = MemoryWritePolicy(min_confidence=0.6)
    with pytest.raises(MemoryWriteRejectedError, match="confidence"):
        policy.validate(_record(confidence=0.2))


def test_validate_ignores_ungated_kinds() -> None:
    policy = MemoryWritePolicy()
    policy.validate(_record(kind="working", source_refs=[], confidence=0.0))
    policy.validate(_record(kind="session", source_refs=[], confidence=0.0))
    policy.validate(_record(kind="episodic", source_refs=[], confidence=0.0))


def test_validate_gates_procedural_kind_too() -> None:
    policy = MemoryWritePolicy()
    with pytest.raises(MemoryWriteRejectedError):
        policy.validate(_record(kind="procedural", source_refs=[]))
