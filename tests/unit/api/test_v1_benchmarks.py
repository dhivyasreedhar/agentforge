from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from agentforge.agents.orchestrator import AgentOrchestrator
from agentforge.api.app import create_app
from agentforge.core.errors import AgentForgeError
from agentforge.scenarios.definitions import SCENARIOS_BY_ID
from tests.unit.api._builders import AUTH_HEADERS, agent_state, override_settings

_KNOWN_SCENARIO = next(iter(SCENARIOS_BY_ID))


@pytest.fixture
def client() -> TestClient:
    app = create_app()
    override_settings(app, database_url=None)
    return TestClient(app)


def test_run_benchmark_404s_for_unknown_scenario(client: TestClient) -> None:
    response = client.post(
        "/v1/benchmarks/run", json={"scenario_id": "not-a-real-scenario"}, headers=AUTH_HEADERS
    )
    assert response.status_code == 404


def test_run_benchmark_scores_a_successful_run(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_run_golden_scenario(
        scenario_id: str, **kwargs: object
    ) -> tuple[object, str, object]:
        state = agent_state(status="done")
        return object(), "t1", AgentOrchestrator.build_result(state)

    async def fake_score_scenario_run(
        task_id: str, scenario_id: str, **kwargs: object
    ) -> list[object]:
        return []

    monkeypatch.setattr(
        "agentforge.api.v1.benchmarks.run_golden_scenario", fake_run_golden_scenario
    )
    monkeypatch.setattr("agentforge.api.v1.benchmarks.score_scenario_run", fake_score_scenario_run)
    response = client.post(
        "/v1/benchmarks/run", json={"scenario_id": _KNOWN_SCENARIO}, headers=AUTH_HEADERS
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 1
    assert body[0]["scenario_id"] == _KNOWN_SCENARIO
    assert body[0]["task_id"] == "t1"
    assert body[0]["status"] == "done"


def test_run_benchmark_reports_a_scenario_error_without_failing_the_request(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_run_golden_scenario(
        scenario_id: str, **kwargs: object
    ) -> tuple[object, str, object]:
        raise AgentForgeError("fault injection failed")

    monkeypatch.setattr(
        "agentforge.api.v1.benchmarks.run_golden_scenario", fake_run_golden_scenario
    )
    response = client.post(
        "/v1/benchmarks/run", json={"scenario_id": _KNOWN_SCENARIO}, headers=AUTH_HEADERS
    )
    assert response.status_code == 200
    body = response.json()
    assert body[0]["status"] == "error"
    assert body[0]["task_id"] is None
