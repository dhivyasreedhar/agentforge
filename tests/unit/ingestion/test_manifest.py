from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from agentforge.ingestion.manifest import IngestionManifest, ManifestEntry


def _entry(
    path: str, *, content_hash: str = "h1", change_token: str | None = "t1"
) -> ManifestEntry:
    return ManifestEntry(
        relative_path=path,
        content_hash=content_hash,
        change_token=change_token,
        revision="abc123",
        document_id=f"doc-{path}",
        document_type="markdown",
        last_seen_at=datetime.now(UTC),
    )


def test_load_missing_manifest_returns_empty(tmp_path: Path) -> None:
    manifest = IngestionManifest.load(tmp_path / "manifest.json", "my-source")
    assert manifest.source_name == "my-source"
    assert manifest.entries == {}


def test_save_and_reload_round_trips(tmp_path: Path) -> None:
    manifest = IngestionManifest(source_name="my-source")
    manifest.update(_entry("docs/a.md"))
    path = tmp_path / "manifest.json"
    manifest.save(path)

    reloaded = IngestionManifest.load(path, "my-source")
    assert "docs/a.md" in reloaded.entries
    assert reloaded.entries["docs/a.md"].content_hash == "h1"


def test_matches_change_token_true_only_for_known_matching_path() -> None:
    manifest = IngestionManifest(source_name="s")
    manifest.update(_entry("a.md", change_token="tok-1"))

    assert manifest.matches_change_token("a.md", "tok-1") is True
    assert manifest.matches_change_token("a.md", "tok-2") is False  # changed upstream
    assert manifest.matches_change_token("unknown.md", "tok-1") is False  # never seen
    assert manifest.matches_change_token("a.md", None) is False  # connector has no cheap token


def test_matches_content_hash_is_the_fallback_check() -> None:
    manifest = IngestionManifest(source_name="s")
    manifest.update(_entry("a.md", content_hash="hash-abc"))

    assert manifest.matches_content_hash("a.md", "hash-abc") is True
    assert manifest.matches_content_hash("a.md", "hash-xyz") is False
    assert manifest.matches_content_hash("unknown.md", "hash-abc") is False


def test_missing_upstream_detects_deleted_paths() -> None:
    manifest = IngestionManifest(source_name="s")
    manifest.update(_entry("kept.md"))
    manifest.update(_entry("deleted.md"))

    missing = manifest.missing_upstream({"kept.md", "new.md"})
    assert missing == ["deleted.md"]
