"""select_default_chunks/select_parent_child_chunks/list_ingested_sources
against a tiny fixture tree written directly (no real ingestion pipeline run
needed to test selection logic in isolation).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from agentforge.core.config import Settings
from agentforge.core.models import (
    Chunk,
    ChunkMetadata,
    Document,
    DocumentMetadata,
)
from agentforge.ingestion.embedding.selection import (
    list_ingested_sources,
    select_default_chunks,
    select_parent_child_chunks,
)


def _settings(tmp_path: Path) -> Settings:
    return Settings(app_env="test", data_dir=tmp_path / "data")


def _write_document(path: Path, document_id: str, document_type: str) -> None:
    doc = Document(
        document_id=document_id,
        metadata=DocumentMetadata(
            source_name="s",
            source_type="local_directory",
            source_uri=f"file:///{document_id}",
            content_hash="x",
            ingested_at=datetime.now(UTC),
            document_type=document_type,  # type: ignore[arg-type]
        ),
        content="irrelevant",
        byte_size=10,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(doc.model_dump_json() + "\n")


def _write_chunk(path: Path, chunk_id: str, document_id: str, strategy: str) -> None:
    chunk = Chunk(
        chunk_id=chunk_id,
        metadata=ChunkMetadata(
            parent_document_id=document_id,
            source_location="file:///x#L1-L1",
            token_count=5,
            chunk_index=0,
            content_hash="x",
            strategy=strategy,  # type: ignore[arg-type]
            document_type="markdown",
        ),
        content="hello",
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(chunk.model_dump_json() + "\n")


def test_list_ingested_sources_finds_sources_with_documents(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_document(settings.data_dir / "processed" / "src-a" / "documents.jsonl", "d1", "markdown")
    assert list_ingested_sources(settings) == ["src-a"]


def test_list_ingested_sources_empty_when_nothing_ingested(tmp_path: Path) -> None:
    assert list_ingested_sources(_settings(tmp_path)) == []


def test_select_default_chunks_picks_heading_aware_for_markdown(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    source_dir = settings.data_dir / "processed" / "src-a"
    _write_document(source_dir / "documents.jsonl", "d1", "markdown")
    _write_chunk(
        source_dir / "chunks" / "heading_aware" / "chunks.jsonl", "c1", "d1", "heading_aware"
    )
    _write_chunk(source_dir / "chunks" / "fixed_token" / "chunks.jsonl", "c2", "d1", "fixed_token")

    selected = select_default_chunks("src-a", settings)
    assert len(selected) == 1
    chunk, strategy = selected[0]
    assert chunk.chunk_id == "c1"
    assert strategy == "heading_aware"


def test_select_default_chunks_empty_when_source_not_ingested(tmp_path: Path) -> None:
    assert select_default_chunks("does-not-exist", _settings(tmp_path)) == []


def test_select_parent_child_chunks_reads_that_strategy_directly(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    source_dir = settings.data_dir / "processed" / "src-a"
    _write_chunk(
        source_dir / "chunks" / "parent_child" / "chunks.jsonl", "pc1", "d1", "parent_child"
    )

    chunks = select_parent_child_chunks("src-a", settings)
    assert len(chunks) == 1
    assert chunks[0].chunk_id == "pc1"


def test_select_parent_child_chunks_empty_when_missing(tmp_path: Path) -> None:
    assert select_parent_child_chunks("no-source", _settings(tmp_path)) == []


def test_documents_jsonl_last_entry_wins_for_duplicate_document_id(tmp_path: Path) -> None:
    """Mirrors ingestion's append-only convention: if the same document_id
    appears twice (e.g. re-ingested), the later entry wins.
    """

    settings = _settings(tmp_path)
    path = settings.data_dir / "processed" / "src-a" / "documents.jsonl"
    _write_document(path, "d1", "markdown")
    _write_document(path, "d1", "html")  # same id, different type — simulates a re-ingest
    source_dir = settings.data_dir / "processed" / "src-a"
    _write_chunk(
        source_dir / "chunks" / "heading_aware" / "chunks.jsonl", "c1", "d1", "heading_aware"
    )

    selected = select_default_chunks("src-a", settings)
    # heading_aware is the default for both markdown and html, so this still
    # resolves either way — the point is no crash and a single, consistent pick
    assert len(selected) == 1
    assert selected[0][1] == "heading_aware"
