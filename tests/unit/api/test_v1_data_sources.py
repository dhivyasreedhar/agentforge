from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentforge.api.app import create_app
from agentforge.ingestion.report import IngestionReport
from tests.unit.api._builders import AUTH_HEADERS, override_settings

_KNOWN_SOURCE = "otel-io-concepts"


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    app = create_app()
    override_settings(app, data_dir=tmp_path)
    return TestClient(app)


def test_list_data_sources_includes_the_known_source(client: TestClient) -> None:
    response = client.get("/v1/data-sources", headers=AUTH_HEADERS)
    assert response.status_code == 200
    names = [s["name"] for s in response.json()]
    assert _KNOWN_SOURCE in names


def test_get_stats_404s_for_unknown_source(client: TestClient) -> None:
    response = client.get("/v1/data-sources/not-a-real-source/stats", headers=AUTH_HEADERS)
    assert response.status_code == 404


def test_get_stats_for_known_source_before_any_ingest(client: TestClient) -> None:
    response = client.get(f"/v1/data-sources/{_KNOWN_SOURCE}/stats", headers=AUTH_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == _KNOWN_SOURCE
    assert body["documents_in_manifest"] == 0
    assert body["latest_report"] is None


def test_trigger_ingest_404s_for_unknown_source(client: TestClient) -> None:
    response = client.post("/v1/data-sources/not-a-real-source/ingest", headers=AUTH_HEADERS)
    assert response.status_code == 404


def test_trigger_ingest_runs_the_pipeline_in_the_background(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    class _FakePipeline:
        def __init__(self, config: object, *, settings: object) -> None:
            pass

        async def run(self) -> IngestionReport:
            calls.append("ran")
            now = datetime.now(UTC)
            return IngestionReport(
                source_name=_KNOWN_SOURCE,
                started_at=now,
                finished_at=now,
                duration_seconds=0.0,
                items_discovered=0,
                items_fetched=0,
                items_parsed=0,
                items_skipped_unchanged=0,
                items_deduplicated=0,
                items_failed=0,
                items_missing_upstream=0,
                bytes_downloaded=0,
                documents_path="documents.jsonl",
            )

        async def aclose(self) -> None:
            calls.append("closed")

    monkeypatch.setattr("agentforge.api.v1.data_sources.IngestionPipeline", _FakePipeline)
    response = client.post(f"/v1/data-sources/{_KNOWN_SOURCE}/ingest", headers=AUTH_HEADERS)
    assert response.status_code == 202
    assert calls == ["ran", "closed"]
