from __future__ import annotations

import pytest


@pytest.fixture
def api_token(monkeypatch: pytest.MonkeyPatch) -> str:
    token = "test-secret-token"
    monkeypatch.setenv("API_AUTH_TOKEN", token)
    return token


@pytest.fixture
def auth_headers(api_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_token}"}
