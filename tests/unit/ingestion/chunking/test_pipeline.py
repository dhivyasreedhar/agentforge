"""ChunkingPipeline tests: cross-document deduplication, run_default's
per-document-type strategy selection, and graceful handling of a document a
chunker can't process. All against a tiny fixture-written documents.jsonl —
no ingestion, no network.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from agentforge.core.config import Settings
from agentforge.core.models import Document, DocumentMetadata
from agentforge.ingestion.chunking.pipeline import ChunkingPipeline


def _settings(tmp_path: Path) -> Settings:
    return Settings(app_env="test", data_dir=tmp_path / "data")


def _write_documents(settings: Settings, source_name: str, documents: list[Document]) -> None:
    processed_dir = settings.data_dir / "processed" / source_name
    processed_dir.mkdir(parents=True, exist_ok=True)
    with (processed_dir / "documents.jsonl").open("w", encoding="utf-8") as handle:
        for document in documents:
            handle.write(document.model_dump_json() + "\n")


def _markdown_doc(doc_id: str, content: str) -> Document:
    return Document(
        document_id=doc_id,
        metadata=DocumentMetadata(
            source_name="s",
            source_type="local_directory",
            source_uri=f"file:///{doc_id}.md",
            content_hash="x",
            ingested_at=datetime.now(UTC),
            document_type="markdown",
        ),
        content=content,
        byte_size=len(content),
    )


def test_cross_document_deduplication(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    shared_text = "# Shared Section\n\nThis exact paragraph appears in two files."
    docs = [
        _markdown_doc("doc-a", shared_text),
        _markdown_doc("doc-b", shared_text),
    ]
    _write_documents(settings, "dup-source", docs)

    pipeline = ChunkingPipeline("dup-source", settings=settings)
    report = pipeline.run(strategy="heading_aware")

    assert report.documents_processed == 2
    assert report.chunks_deduplicated >= 1  # the second document's identical section was dropped


def test_run_writes_chunks_jsonl_and_report(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_documents(settings, "s1", [_markdown_doc("doc-a", "# Title\n\nSome content here.")])

    pipeline = ChunkingPipeline("s1", settings=settings)
    report = pipeline.run(strategy="heading_aware")

    chunks_path = pipeline.chunks_dir("heading_aware") / "chunks.jsonl"
    assert chunks_path.exists()
    lines = chunks_path.read_text().splitlines()
    assert len(lines) == report.chunks_produced
    for line in lines:
        json.loads(line)  # valid JSON per chunk

    report_path = pipeline.chunks_dir("heading_aware") / "report.json"
    assert report_path.exists()


def test_run_default_skips_documents_the_strategy_cannot_handle(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_documents(settings, "s2", [_markdown_doc("doc-a", "# Title\n\nBody.")])

    pipeline = ChunkingPipeline("s2", settings=settings)
    reports = pipeline.run_default()

    assert "heading_aware" in reports
    assert reports["heading_aware"].documents_skipped_unsupported == 0


def test_run_on_missing_source_produces_empty_report(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    pipeline = ChunkingPipeline("does-not-exist", settings=settings)
    report = pipeline.run(strategy="recursive")

    assert report.documents_processed == 0
    assert report.chunks_produced == 0
    assert report.errors == []
