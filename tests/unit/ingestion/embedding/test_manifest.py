from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from agentforge.ingestion.embedding.manifest import (
    IndexManifest,
    IndexManifestEntry,
    IndexVersion,
)


def test_load_missing_manifest_returns_empty(tmp_path: Path) -> None:
    manifest = IndexManifest.load(tmp_path / "manifest.json")
    assert manifest.entries == {}


def test_is_unchanged_true_only_for_matching_hash() -> None:
    manifest = IndexManifest()
    manifest.update(
        IndexManifestEntry(chunk_id="c1", content_hash="h1", indexed_at=datetime.now(UTC))
    )
    assert manifest.is_unchanged("c1", "h1") is True
    assert manifest.is_unchanged("c1", "h2-changed") is False
    assert manifest.is_unchanged("unknown-chunk", "h1") is False


def test_missing_from_detects_deleted_chunks() -> None:
    manifest = IndexManifest()
    manifest.update(
        IndexManifestEntry(chunk_id="kept", content_hash="h", indexed_at=datetime.now(UTC))
    )
    manifest.update(
        IndexManifestEntry(chunk_id="deleted", content_hash="h", indexed_at=datetime.now(UTC))
    )
    assert manifest.missing_from({"kept", "new-chunk"}) == ["deleted"]


def test_manifest_save_and_reload_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    manifest = IndexManifest()
    manifest.update(
        IndexManifestEntry(chunk_id="c1", content_hash="h1", indexed_at=datetime.now(UTC))
    )
    manifest.save(path)

    reloaded = IndexManifest.load(path)
    assert reloaded.is_unchanged("c1", "h1")


def test_index_version_compatible_requires_same_dense_and_sparse_models() -> None:
    v1 = IndexVersion(
        dense_model="model-a",
        dense_dimensions=384,
        sparse_model="bm25",
        chunking_strategies_included=["heading_aware"],
        created_at=datetime.now(UTC),
    )
    v2 = v1.model_copy(update={"created_at": datetime.now(UTC)})
    assert v1.is_compatible_with(v2) is True

    v3 = v1.model_copy(update={"dense_model": "model-b"})
    assert v1.is_compatible_with(v3) is False

    v4 = v1.model_copy(update={"dense_dimensions": 768})
    assert v1.is_compatible_with(v4) is False


def test_index_version_load_missing_returns_none(tmp_path: Path) -> None:
    assert IndexVersion.load(tmp_path / "version.json") is None


def test_index_version_save_and_reload(tmp_path: Path) -> None:
    path = tmp_path / "version.json"
    version = IndexVersion(
        dense_model="model-a",
        dense_dimensions=384,
        sparse_model="bm25",
        chunking_strategies_included=["heading_aware", "ast_code"],
        created_at=datetime.now(UTC),
    )
    version.save(path)
    reloaded = IndexVersion.load(path)
    assert reloaded is not None
    assert reloaded.dense_model == "model-a"
    assert reloaded.chunking_strategies_included == ["heading_aware", "ast_code"]
