from __future__ import annotations

from fastapi.testclient import TestClient

from agentforge.api.app import create_app


def test_root_endpoint() -> None:
    client = TestClient(create_app())
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "agentforge"
    assert "version" in body


def test_health_endpoint_ok_when_nothing_configured(unset_infra_env: None) -> None:
    client = TestClient(create_app())
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert len(body["components"]) == 3
