from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentforge.api.app import create_app


def test_protected_route_fails_closed_when_auth_not_configured(
    unset_infra_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
    client = TestClient(create_app())
    response = client.get("/v1/models")
    assert response.status_code == 503


def test_protected_route_rejects_missing_credentials(unset_infra_env: None, api_token: str) -> None:
    client = TestClient(create_app())
    response = client.get("/v1/models")
    assert response.status_code == 401


def test_protected_route_rejects_wrong_token(unset_infra_env: None, api_token: str) -> None:
    client = TestClient(create_app())
    response = client.get("/v1/models", headers={"Authorization": "Bearer wrong-token"})
    assert response.status_code == 401


def test_protected_route_accepts_correct_token(
    unset_infra_env: None, auth_headers: dict[str, str]
) -> None:
    client = TestClient(create_app())
    response = client.get("/v1/models", headers=auth_headers)
    assert response.status_code == 200


def test_root_and_health_stay_open_without_a_token(unset_infra_env: None) -> None:
    client = TestClient(create_app())
    assert client.get("/").status_code == 200
    assert client.get("/health").status_code == 200
