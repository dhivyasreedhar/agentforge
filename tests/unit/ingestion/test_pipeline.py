"""Pipeline-level tests, exercised against a real LocalDirectoryConnector
pointed at a tmp directory — this is the pipeline's own orchestration logic
under test (manifest updates, dedup, failure handling, incremental sync), not
network behavior, so a real-but-local connector is both realistic and fast.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentforge.core.config import Settings
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.manifest import IngestionManifest
from agentforge.ingestion.pipeline import IngestionPipeline


def _settings(tmp_path: Path) -> Settings:
    return Settings(app_env="test", data_dir=tmp_path / "data")


def _config(source_dir: Path, **overrides: object) -> SourceConfig:
    defaults: dict[str, object] = {
        "name": "pipeline-test",
        "connector_type": "local_directory",
        "license": "MIT",
        "path": str(source_dir),
        "include_globs": ["*"],
        "max_items": 100,
    }
    defaults.update(overrides)
    return SourceConfig.model_validate(defaults)


@pytest.mark.asyncio
async def test_first_run_ingests_all_documents(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "a.md").write_text("# A\nContent A")
    (source_dir / "b.md").write_text("# B\nContent B")

    pipeline = IngestionPipeline(_config(source_dir), settings=_settings(tmp_path))
    report = await pipeline.run()

    assert report.items_discovered == 2
    assert report.items_parsed == 2
    assert report.items_skipped_unchanged == 0
    assert report.items_failed == 0

    documents = [json.loads(line) for line in pipeline.documents_path.read_text().splitlines()]
    assert len(documents) == 2


@pytest.mark.asyncio
async def test_second_run_skips_unchanged_documents(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "a.md").write_text("# A\nContent A")

    settings = _settings(tmp_path)
    config = _config(source_dir)

    first = await IngestionPipeline(config, settings=settings).run()
    assert first.items_parsed == 1

    second = await IngestionPipeline(config, settings=settings).run()
    assert second.items_parsed == 0
    assert second.items_skipped_unchanged == 1
    assert second.items_fetched == 0  # the change-token fast path skipped the read entirely


@pytest.mark.asyncio
async def test_modified_file_is_reingested(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    target = source_dir / "a.md"
    target.write_text("# A\nOriginal")

    settings = _settings(tmp_path)
    config = _config(source_dir)
    pipeline = IngestionPipeline(config, settings=settings)
    await pipeline.run()

    target.write_text("# A\nRevised content, now much longer than before")
    second = await IngestionPipeline(config, settings=settings).run()

    assert second.items_parsed == 1
    assert second.items_skipped_unchanged == 0

    documents = [json.loads(line) for line in pipeline.documents_path.read_text().splitlines()]
    assert len(documents) == 2  # append-only: both the original and revised version are recorded
    assert documents[-1]["content"].strip().endswith("before")


@pytest.mark.asyncio
async def test_duplicate_content_across_files_is_deduplicated(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "a.md").write_text("# Same\nIdentical content")
    (source_dir / "b.md").write_text("# Same\nIdentical content")

    report = await IngestionPipeline(_config(source_dir), settings=_settings(tmp_path)).run()

    assert report.items_parsed == 2  # both are still parsed and recorded
    assert report.items_deduplicated == 1  # but one is flagged as a duplicate of the other


@pytest.mark.asyncio
async def test_malformed_document_is_recorded_as_a_failure_not_a_crash(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "good.md").write_text("# Good\nFine content")
    (source_dir / "bad.md").write_bytes(b"\xff\xfe not valid utf-8")

    report = await IngestionPipeline(_config(source_dir), settings=_settings(tmp_path)).run()

    assert report.items_discovered == 2
    assert report.items_parsed == 1
    assert report.items_failed == 1
    assert any("bad.md" in error for error in report.errors)


@pytest.mark.asyncio
async def test_connector_failure_produces_a_failed_report_not_an_exception(tmp_path: Path) -> None:
    missing_dir = tmp_path / "does-not-exist"
    pipeline = IngestionPipeline(_config(missing_dir), settings=_settings(tmp_path))

    report = await pipeline.run()

    assert report.items_discovered == 0
    assert report.items_failed == 0
    assert any("list_items failed" in error for error in report.errors)


@pytest.mark.asyncio
async def test_manifest_and_report_are_persisted_to_disk(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    (source_dir / "a.md").write_text("# A")

    settings = _settings(tmp_path)
    pipeline = IngestionPipeline(_config(source_dir), settings=settings)
    await pipeline.run()

    assert pipeline.manifest_path.exists()
    manifest = IngestionManifest.load(pipeline.manifest_path, "pipeline-test")
    assert "a.md" in manifest.entries

    reports = list(pipeline.reports_dir.glob("*.json"))
    assert len(reports) == 1


@pytest.mark.asyncio
async def test_missing_upstream_file_is_detected_across_runs(tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    doomed = source_dir / "will-be-deleted.md"
    doomed.write_text("# Temporary")
    (source_dir / "stays.md").write_text("# Permanent")

    settings = _settings(tmp_path)
    config = _config(source_dir)
    await IngestionPipeline(config, settings=settings).run()

    doomed.unlink()
    second = await IngestionPipeline(config, settings=settings).run()

    assert second.items_missing_upstream == 1
