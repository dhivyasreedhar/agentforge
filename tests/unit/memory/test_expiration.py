from __future__ import annotations

from datetime import UTC, datetime, timedelta

from agentforge.core.models import MemoryRecord
from agentforge.memory.expiration import default_expires_at, is_expired


def _record(**overrides: object) -> MemoryRecord:
    now = datetime.now(UTC)
    defaults: dict[str, object] = {
        "record_id": "r1",
        "kind": "semantic",
        "content": "a fact",
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return MemoryRecord(**defaults)  # type: ignore[arg-type]


def test_default_expires_at_is_none_for_long_lived_kinds() -> None:
    now = datetime.now(UTC)
    assert default_expires_at("semantic", created_at=now) is None
    assert default_expires_at("episodic", created_at=now) is None
    assert default_expires_at("procedural", created_at=now) is None


def test_default_expires_at_is_set_for_working_and_session() -> None:
    now = datetime.now(UTC)
    assert default_expires_at("working", created_at=now) is not None
    assert default_expires_at("session", created_at=now) is not None


def test_is_expired_false_with_no_expires_at() -> None:
    record = _record(expires_at=None)
    assert is_expired(record, now=datetime.now(UTC)) is False


def test_is_expired_true_after_expires_at() -> None:
    now = datetime.now(UTC)
    record = _record(expires_at=now - timedelta(seconds=1))
    assert is_expired(record, now=now) is True


def test_is_expired_false_before_expires_at() -> None:
    now = datetime.now(UTC)
    record = _record(expires_at=now + timedelta(seconds=60))
    assert is_expired(record, now=now) is False


def test_is_expired_true_for_already_expired_or_deleted_status() -> None:
    now = datetime.now(UTC)
    assert is_expired(_record(status="expired"), now=now) is True
    assert is_expired(_record(status="deleted"), now=now) is True
