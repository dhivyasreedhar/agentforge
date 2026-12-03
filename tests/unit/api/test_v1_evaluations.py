from __future__ import annotations

from fastapi.testclient import TestClient

from agentforge.api.app import create_app
from agentforge.scenarios.definitions import SCENARIOS_BY_ID
from tests.unit.api._builders import AUTH_HEADERS, override_settings


def test_list_evaluations_is_empty_without_a_database() -> None:
    app = create_app()
    override_settings(app, database_url=None)
    client = TestClient(app)
    response = client.get("/v1/evaluations", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.json() == []


def test_evaluation_history_for_known_scenario_is_empty_without_a_database() -> None:
    scenario_id = next(iter(SCENARIOS_BY_ID))
    app = create_app()
    override_settings(app, database_url=None)
    client = TestClient(app)
    response = client.get(f"/v1/evaluations/{scenario_id}", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.json() == []


def test_evaluation_history_404s_for_unknown_scenario() -> None:
    app = create_app()
    override_settings(app, database_url=None)
    client = TestClient(app)
    response = client.get("/v1/evaluations/not-a-real-scenario", headers=AUTH_HEADERS)
    assert response.status_code == 404
