"""End-to-end, no-network test: ingest the hand-written sample corpus
(tests/fixtures/sample_corpus/ — markdown, HTML, Python, Ruby, a log file)
via the existing `LocalDirectoryConnector`, then run the chunking pipeline's
`--compare` mode against it. This is exactly the "sample dataset for tests
and CI without depending on external network access" the Phase 4 request
asked for — it exercises the real ingestion + chunking pipelines end to end,
just against local fixtures instead of the live sources in
tests/integration/.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from agentforge.core.config import Settings
from agentforge.core.models import Chunk
from agentforge.ingestion.chunking.pipeline import ChunkingPipeline
from agentforge.ingestion.config import SourceConfig
from agentforge.ingestion.pipeline import IngestionPipeline

FIXTURE_CORPUS = Path(__file__).resolve().parents[2] / "fixtures" / "sample_corpus"


def _settings(tmp_path: Path) -> Settings:
    return Settings(app_env="test", data_dir=tmp_path / "data")


def _ingestion_config() -> SourceConfig:
    return SourceConfig(
        name="sample-corpus",
        connector_type="local_directory",
        license="MIT (test fixture, authored for this project)",
        path=str(FIXTURE_CORPUS),
        include_globs=["*.md", "*.html", "*.py", "*.rb", "*.log"],
        max_items=50,
    )


@pytest.mark.asyncio
async def test_ingest_sample_corpus(tmp_path: Path) -> None:
    assert FIXTURE_CORPUS.exists(), "sample corpus fixture directory is missing"
    settings = _settings(tmp_path)
    ingestion = IngestionPipeline(_ingestion_config(), settings=settings)
    report = await ingestion.run()

    assert report.items_failed == 0, report.errors
    assert report.items_parsed == 5  # md, html, py, rb, log


@pytest.mark.asyncio
async def test_chunk_sample_corpus_compare_mode(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    ingestion = IngestionPipeline(_ingestion_config(), settings=settings)
    await ingestion.run()

    chunking = ChunkingPipeline("sample-corpus", settings=settings)
    reports = chunking.run_compare()

    assert "heading_aware" in reports
    assert "ast_code" in reports
    assert "heuristic_code" in reports
    assert "fixed_token" in reports
    assert "recursive" in reports
    for strategy, report in reports.items():
        assert not report.errors, f"{strategy}: {report.errors}"
        assert report.chunks_produced > 0, f"{strategy} produced no chunks"


@pytest.mark.asyncio
async def test_heading_aware_preserves_troubleshooting_and_config_sections(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    ingestion = IngestionPipeline(_ingestion_config(), settings=settings)
    await ingestion.run()

    chunking = ChunkingPipeline("sample-corpus", settings=settings)
    chunking.run(strategy="heading_aware")

    chunks_path = chunking.chunks_dir("heading_aware") / "chunks.jsonl"

    chunks = [Chunk.model_validate_json(line) for line in chunks_path.read_text().splitlines()]

    breadcrumbs = [c.metadata.heading_context for c in chunks]
    assert any("Troubleshooting" in b for b in breadcrumbs)
    assert any("Configuration" in b for b in breadcrumbs)
    assert any("Service won't start" in b for b in breadcrumbs)

    # the yaml config example inside "## Configuration" survived intact in some chunk
    assert any("pool_size: 10" in c.content and "server:" in c.content for c in chunks)


@pytest.mark.asyncio
async def test_ast_chunker_finds_widget_store_symbols(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    ingestion = IngestionPipeline(_ingestion_config(), settings=settings)
    await ingestion.run()

    chunking = ChunkingPipeline("sample-corpus", settings=settings)
    chunking.run(strategy="ast_code")

    chunks_path = chunking.chunks_dir("ast_code") / "chunks.jsonl"

    chunks = [Chunk.model_validate_json(line) for line in chunks_path.read_text().splitlines()]
    symbol_names = {tuple(c.metadata.heading_context) for c in chunks}

    assert ("make_widget_id",) in symbol_names
    assert ("WidgetStore",) in symbol_names


@pytest.mark.asyncio
async def test_heuristic_chunker_finds_ruby_class_and_function(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    ingestion = IngestionPipeline(_ingestion_config(), settings=settings)
    await ingestion.run()

    chunking = ChunkingPipeline("sample-corpus", settings=settings)
    chunking.run(strategy="heuristic_code")

    chunks_path = chunking.chunks_dir("heuristic_code") / "chunks.jsonl"

    chunks = [Chunk.model_validate_json(line) for line in chunks_path.read_text().splitlines()]
    symbol_names = {tuple(c.metadata.heading_context) for c in chunks}

    assert ("WidgetNotifier",) in symbol_names
    assert ("standalone_helper",) in symbol_names
