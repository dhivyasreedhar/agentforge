from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentforge.api.app import create_app
from agentforge.core.errors import PersistenceError
from agentforge.core.models import AgentState
from tests.unit.api._builders import AUTH_HEADERS, agent_state, override_settings


@pytest.fixture
def client() -> TestClient:
    app = create_app()
    override_settings(app)
    return TestClient(app)


def test_create_agent_task_requires_goal_or_workflow(client: TestClient) -> None:
    response = client.post("/v1/agent-tasks", json={}, headers=AUTH_HEADERS)
    assert response.status_code == 400


def test_create_agent_task_rejects_unknown_budget_policy(client: TestClient) -> None:
    response = client.post(
        "/v1/agent-tasks",
        json={"goal": "investigate", "budget_policy": "not-a-real-policy"},
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 400


def test_create_agent_task_launches_in_background_and_returns_202(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    async def fake_run_agent_task(task: object, **kwargs: object) -> AgentState:
        calls.append("ran")
        return agent_state()

    monkeypatch.setattr(
        "agentforge.api.v1.agent_tasks.agent_sdk.run_agent_task", fake_run_agent_task
    )
    response = client.post(
        "/v1/agent-tasks", json={"goal": "investigate the checkout latency"}, headers=AUTH_HEADERS
    )
    assert response.status_code == 202
    body = response.json()
    assert "task_id" in body
    assert calls == ["ran"]


def test_get_agent_task_404s_when_missing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_get_task_status(task_id: str, **kwargs: object) -> AgentState | None:
        return None

    monkeypatch.setattr(
        "agentforge.api.v1.agent_tasks.agent_sdk.get_task_status", fake_get_task_status
    )
    response = client.get("/v1/agent-tasks/missing", headers=AUTH_HEADERS)
    assert response.status_code == 404


def test_get_agent_task_returns_the_state_when_found(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_get_task_status(task_id: str, **kwargs: object) -> AgentState | None:
        return agent_state(task_id)

    monkeypatch.setattr(
        "agentforge.api.v1.agent_tasks.agent_sdk.get_task_status", fake_get_task_status
    )
    response = client.get("/v1/agent-tasks/t1", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.json()["task_id"] == "t1"


def test_cancel_agent_task_maps_persistence_error_to_404(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_cancel_agent_task(task_id: str, **kwargs: object) -> AgentState:
        raise PersistenceError(f"no task {task_id!r}")

    monkeypatch.setattr(
        "agentforge.api.v1.agent_tasks.agent_sdk.cancel_agent_task", fake_cancel_agent_task
    )
    response = client.post("/v1/agent-tasks/missing/cancel", headers=AUTH_HEADERS)
    assert response.status_code == 404


def test_approve_agent_task_step(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_approve_step(task_id: str, **kwargs: object) -> AgentState:
        return agent_state(task_id, status="running")

    monkeypatch.setattr("agentforge.api.v1.agent_tasks.agent_sdk.approve_step", fake_approve_step)
    response = client.post("/v1/agent-tasks/t1/approve", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.json()["status"] == "running"


def test_reject_agent_task_step(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_reject_step(task_id: str, **kwargs: object) -> AgentState:
        return agent_state(task_id, status="failed")

    monkeypatch.setattr("agentforge.api.v1.agent_tasks.agent_sdk.reject_step", fake_reject_step)
    response = client.post("/v1/agent-tasks/t1/reject", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.json()["status"] == "failed"


def test_agent_task_routes_require_auth(client: TestClient) -> None:
    assert client.get("/v1/agent-tasks/t1").status_code == 401
