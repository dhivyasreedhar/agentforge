"""Integration tests against the five real, live sources configured in
configs/ingestion/sources.yaml. Require real network access to GitHub (git and
the REST API) — skipped by default (see pyproject.toml's `-m "not integration"`
default), run explicitly with `pytest -m integration tests/integration/`.

These assert real counts and real incremental-sync behavior against live
upstream data, not fixtures — exactly what Phase 1's "run it for real and
report actual results" requirement needs evidence for.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.config import Settings
from agentforge.ingestion.config import load_ingestion_config
from agentforge.ingestion.pipeline import IngestionPipeline

pytestmark = pytest.mark.integration

CONFIG_PATH = Path(__file__).resolve().parents[2] / "configs" / "ingestion" / "sources.yaml"


def _settings(tmp_path: Path) -> Settings:
    return Settings(app_env="test", data_dir=tmp_path / "data")


@pytest.fixture(params=load_ingestion_config(CONFIG_PATH).sources, ids=lambda s: s.name)
def source(request: pytest.FixtureRequest) -> object:
    return request.param


@pytest.mark.asyncio
async def test_real_source_ingests_at_least_one_document(source: object, tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    pipeline = IngestionPipeline(source, settings=settings)  # type: ignore[arg-type]
    try:
        report = await pipeline.run()
    finally:
        await pipeline.aclose()

    assert report.items_discovered >= 1
    assert report.items_parsed >= 1
    assert report.items_failed == 0, report.errors
    assert report.bytes_downloaded > 0


@pytest.mark.asyncio
async def test_real_source_second_run_is_incremental(source: object, tmp_path: Path) -> None:
    settings = _settings(tmp_path)

    first_pipeline = IngestionPipeline(source, settings=settings)  # type: ignore[arg-type]
    try:
        first = await first_pipeline.run()
    finally:
        await first_pipeline.aclose()

    second_pipeline = IngestionPipeline(source, settings=settings)  # type: ignore[arg-type]
    try:
        second = await second_pipeline.run()
    finally:
        await second_pipeline.aclose()

    assert second.items_parsed == 0
    assert second.items_skipped_unchanged == first.items_parsed + first.items_skipped_unchanged
    assert second.bytes_downloaded < first.bytes_downloaded
