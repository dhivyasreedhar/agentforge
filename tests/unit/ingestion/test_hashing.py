from __future__ import annotations

from agentforge.ingestion.hashing import Deduplicator, content_hash, document_id_for


def test_content_hash_is_stable_sha256() -> None:
    assert content_hash(b"hello") == content_hash(b"hello")
    assert content_hash(b"hello") != content_hash(b"world")
    # known sha256("hello") hex digest
    assert (
        content_hash(b"hello") == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    )


def test_document_id_is_deterministic_and_path_scoped() -> None:
    first = document_id_for("source-a", "docs/readme.md")
    second = document_id_for("source-a", "docs/readme.md")
    different_path = document_id_for("source-a", "docs/other.md")
    different_source = document_id_for("source-b", "docs/readme.md")

    assert first == second
    assert first != different_path
    assert first != different_source


def test_deduplicator_flags_repeat_hash_but_not_first_occurrence() -> None:
    dedup = Deduplicator()
    assert dedup.check("hash-1", "doc-1") is None
    assert dedup.check("hash-2", "doc-2") is None
    assert dedup.check("hash-1", "doc-3") == "doc-1"
