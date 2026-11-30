"""Content hashing and in-run deduplication."""

from __future__ import annotations

import hashlib


def content_hash(data: bytes) -> str:
    """sha256 of raw bytes, hex-encoded. The basis for incremental sync's
    unchanged/changed detection and for deduplication.
    """

    return hashlib.sha256(data).hexdigest()


def document_id_for(source_name: str, relative_path: str) -> str:
    """A deterministic document id: stable across re-ingestion runs, so the same
    logical document always gets the same id regardless of content changes.
    """

    return hashlib.sha256(f"{source_name}:{relative_path}".encode()).hexdigest()[:24]


class Deduplicator:
    """Tracks content hashes seen so far *in one pipeline run* and reports which
    document first claimed a given hash. Seeding it from a manifest (see
    `pipeline.py`) extends this across runs too.
    """

    def __init__(self) -> None:
        self._seen: dict[str, str] = {}

    def check(self, hash_: str, document_id: str) -> str | None:
        """Returns the document_id that first claimed `hash_`, if any (i.e. this
        is a duplicate); otherwise records `document_id` as the first claimant
        and returns None.
        """

        existing = self._seen.get(hash_)
        if existing is not None:
            return existing
        self._seen[hash_] = document_id
        return None
