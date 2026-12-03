"""A few `/v1/*` routes exercised against whatever real infra this repo's own
`.env` points at (Postgres, Redis — see `docs/DATA_SOURCES.md`/README for
`docker compose --profile infra up -d`). Skipped by default like every other
integration test (`pytest -m integration`); each test that needs a specific
service skips itself if that service isn't actually reachable right now, since
Docker can silently stop between sessions.
"""

from __future__ import annotations

import socket
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from agentforge.api.app import create_app
from agentforge.core.config import get_settings

TEST_API_TOKEN = "integration-test-token"
AUTH_HEADERS = {"Authorization": f"Bearer {TEST_API_TOKEN}"}


def _reachable(url: str | None) -> bool:
    if url is None:
        return False
    from urllib.parse import urlparse

    parsed = urlparse(url)
    if parsed.hostname is None or parsed.port is None:
        return False
    try:
        with socket.create_connection((parsed.hostname, parsed.port), timeout=2.0):
            return True
    except OSError:
        return False


@pytest.fixture
def skip_unless_postgres_reachable() -> None:
    settings = get_settings()
    if not _reachable(str(settings.database_url) if settings.database_url else None):
        pytest.skip("no Postgres server reachable at the configured DATABASE_URL")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("API_AUTH_TOKEN", TEST_API_TOKEN)
    get_settings.cache_clear()
    try:
        yield TestClient(create_app())
    finally:
        get_settings.cache_clear()


@pytest.mark.integration
def test_health_endpoint_reflects_real_configured_infra(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code in (200, 503)
    body = response.json()
    assert len(body["components"]) == 3
    for component in body["components"]:
        assert component["status"] in ("ok", "unreachable", "not_configured")


@pytest.mark.integration
def test_v1_models_route_lists_the_real_model_registry(client: TestClient) -> None:
    response = client.get("/v1/models", headers=AUTH_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert len(body["models"]) > 0


@pytest.mark.integration
def test_v1_data_sources_route_lists_the_real_ingestion_config(client: TestClient) -> None:
    response = client.get("/v1/data-sources", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert len(response.json()) > 0


@pytest.mark.integration
def test_v1_evaluations_route_reads_from_the_real_database(
    client: TestClient, skip_unless_postgres_reachable: None
) -> None:
    response = client.get("/v1/evaluations", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert isinstance(response.json(), list)


@pytest.mark.integration
def test_v1_memory_route_reads_from_the_real_database(
    client: TestClient, skip_unless_postgres_reachable: None
) -> None:
    response = client.get("/v1/memory", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert isinstance(response.json(), list)


@pytest.mark.integration
def test_v1_routes_reject_an_unauthenticated_request(client: TestClient) -> None:
    response = client.get("/v1/models")
    assert response.status_code == 401
