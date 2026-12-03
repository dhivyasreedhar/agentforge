from __future__ import annotations

from fastapi.testclient import TestClient

from agentforge.api.app import create_app


def test_list_models_returns_the_real_registry_contents(
    unset_infra_env: None, auth_headers: dict[str, str]
) -> None:
    client = TestClient(create_app())
    response = client.get("/v1/models", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert "models" in body
    assert "routes" in body
    assert "tiers" in body
    assert len(body["models"]) > 0
