from __future__ import annotations

from datetime import UTC, datetime

from agentforge.core.models import MemoryQuery, MemoryRecord
from agentforge.memory.store import InMemoryMemoryStore


def _record(record_id: str, **overrides: object) -> MemoryRecord:
    now = datetime.now(UTC)
    defaults: dict[str, object] = {
        "record_id": record_id,
        "kind": "semantic",
        "content": "a fact",
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return MemoryRecord(**defaults)  # type: ignore[arg-type]


async def test_write_and_get_round_trips() -> None:
    store = InMemoryMemoryStore()
    record = _record("r1")
    await store.write(record)
    loaded = await store.get("r1")
    assert loaded == record


async def test_get_returns_none_for_unknown_id() -> None:
    store = InMemoryMemoryStore()
    assert await store.get("missing") is None


async def test_get_returns_none_on_tenant_mismatch() -> None:
    store = InMemoryMemoryStore()
    await store.write(_record("r1", tenant_id="tenant-a"))
    assert await store.get("r1", tenant_id="tenant-b") is None
    assert await store.get("r1", tenant_id="tenant-a") is not None


async def test_query_filters_by_tenant() -> None:
    store = InMemoryMemoryStore()
    await store.write(_record("r1", tenant_id="tenant-a"))
    await store.write(_record("r2", tenant_id="tenant-b"))
    results_a = await store.query(MemoryQuery(tenant_id="tenant-a", k=10))
    assert [r.record_id for r in results_a] == ["r1"]


async def test_query_filters_by_kind_and_task_id() -> None:
    store = InMemoryMemoryStore()
    await store.write(_record("r1", kind="working", task_id="t1"))
    await store.write(_record("r2", kind="semantic", task_id="t1"))
    results = await store.query(MemoryQuery(kind="working", task_id="t1", k=10))
    assert [r.record_id for r in results] == ["r1"]


async def test_query_excludes_expired_by_default() -> None:
    store = InMemoryMemoryStore()
    await store.write(_record("r1", status="expired"))
    assert await store.query(MemoryQuery(k=10)) == []
    assert len(await store.query(MemoryQuery(k=10, include_expired=True))) == 1


async def test_query_respects_min_confidence() -> None:
    store = InMemoryMemoryStore()
    await store.write(_record("r1", confidence=0.4))
    await store.write(_record("r2", confidence=0.9))
    results = await store.query(MemoryQuery(k=10, min_confidence=0.5))
    assert [r.record_id for r in results] == ["r2"]


async def test_delete_removes_record_only_for_matching_tenant() -> None:
    store = InMemoryMemoryStore()
    await store.write(_record("r1", tenant_id="tenant-a"))
    await store.delete("r1", tenant_id="tenant-b")
    assert await store.get("r1", tenant_id="tenant-a") is not None
    await store.delete("r1", tenant_id="tenant-a")
    assert await store.get("r1", tenant_id="tenant-a") is None
