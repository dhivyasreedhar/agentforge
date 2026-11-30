from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from agentforge.core.config import Settings
from agentforge.core.models import Document, DocumentMetadata
from agentforge.ingestion.chunking.analysis import analyze_run, discover_runs
from agentforge.ingestion.chunking.pipeline import ChunkingPipeline


def _settings(tmp_path: Path) -> Settings:
    return Settings(app_env="test", data_dir=tmp_path / "data")


def _write_documents(settings: Settings, source_name: str, contents: list[str]) -> None:
    processed_dir = settings.data_dir / "processed" / source_name
    processed_dir.mkdir(parents=True, exist_ok=True)
    with (processed_dir / "documents.jsonl").open("w", encoding="utf-8") as handle:
        for i, content in enumerate(contents):
            document = Document(
                document_id=f"doc-{i}",
                metadata=DocumentMetadata(
                    source_name=source_name,
                    source_type="local_directory",
                    source_uri=f"file:///{i}.md",
                    content_hash="x",
                    ingested_at=datetime.now(UTC),
                    document_type="markdown",
                ),
                content=content,
                byte_size=len(content),
            )
            handle.write(document.model_dump_json() + "\n")


def test_discover_runs_finds_nothing_before_any_chunking(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert discover_runs(settings) == []


def test_discover_and_analyze_a_real_run(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_documents(settings, "src1", ["# A\n\nSome words here, enough for a chunk."])
    ChunkingPipeline("src1", settings=settings).run(strategy="heading_aware")

    runs = discover_runs(settings)
    assert ("src1", "heading_aware") in runs

    result = analyze_run("src1", "heading_aware", settings=settings)
    assert result["source"] == "src1"
    assert result["total_chunks"] >= 1
    assert result["token_length"]["min"] >= 0
    assert "markdown" in result["chunk_size_by_document_type"]
    assert result["storage"]["bytes_on_disk"] > 0


def test_discover_runs_can_be_limited_to_one_source(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_documents(settings, "src-a", ["# A\n\nBody."])
    _write_documents(settings, "src-b", ["# B\n\nBody."])
    ChunkingPipeline("src-a", settings=settings).run(strategy="heading_aware")
    ChunkingPipeline("src-b", settings=settings).run(strategy="heading_aware")

    assert discover_runs(settings, source_name="src-a") == [("src-a", "heading_aware")]


def test_analyze_run_on_missing_run_returns_empty(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert analyze_run("nope", "heading_aware", settings=settings) == {}
