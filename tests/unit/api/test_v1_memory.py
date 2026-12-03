from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from agentforge.api.app import create_app
from agentforge.core.models import MemoryQuery, MemoryRecord
from tests.unit.api._builders import AUTH_HEADERS, override_settings

_RECORD = MemoryRecord(
    record_id="m1",
    kind="semantic",
    content="the checkout service depends on the payment service",
    source_refs=["tool:search"],
    created_at=datetime.now(UTC),
    updated_at=datetime.now(UTC),
)


class _FakeStore:
    def __init__(self, records: list[MemoryRecord]) -> None:
        self._records = {r.record_id: r for r in records}

    async def query(self, query: MemoryQuery) -> list[MemoryRecord]:
        return list(self._records.values())

    async def get(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None:
        return self._records.get(record_id)

    async def delete(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None:
        return self._records.pop(record_id, None)


class _FakeManager:
    def __init__(self, records: list[MemoryRecord]) -> None:
        self.store = _FakeStore(records)

    async def get(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None:
        return await self.store.get(record_id, tenant_id=tenant_id)

    async def delete(self, record_id: str, *, tenant_id: str | None = None) -> MemoryRecord | None:
        return await self.store.delete(record_id, tenant_id=tenant_id)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    manager = _FakeManager([_RECORD])

    @asynccontextmanager
    async def fake_build_memory_manager(settings: object) -> AsyncIterator[_FakeManager]:
        yield manager

    monkeypatch.setattr("agentforge.api.v1.memory.build_memory_manager", fake_build_memory_manager)
    app = create_app()
    override_settings(app)
    return TestClient(app)


def test_list_memory_returns_the_store_contents(client: TestClient) -> None:
    response = client.get("/v1/memory", headers=AUTH_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["record_id"] == "m1"


def test_get_memory_record_found(client: TestClient) -> None:
    response = client.get("/v1/memory/m1", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.json()["record_id"] == "m1"


def test_get_memory_record_404s_when_missing(client: TestClient) -> None:
    response = client.get("/v1/memory/not-a-real-id", headers=AUTH_HEADERS)
    assert response.status_code == 404


def test_delete_memory_record_removes_it(client: TestClient) -> None:
    response = client.delete("/v1/memory/m1", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.json()["record_id"] == "m1"
    assert client.get("/v1/memory/m1", headers=AUTH_HEADERS).status_code == 404


def test_memory_routes_require_auth(client: TestClient) -> None:
    assert client.get("/v1/memory").status_code == 401
