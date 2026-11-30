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


def text_content_hash(text: str) -> str:
    """sha256 of UTF-8-encoded text — the `content_hash` convenience for chunk
    content, which is always `str` (unlike a freshly-fetched document's raw bytes).
    """

    return content_hash(text.encode("utf-8"))


def chunk_id_for(parent_document_id: str, strategy: str, chunk_index: int) -> str:
    """A deterministic chunk id: stable across re-chunking runs of the same
    strategy against unchanged content. Tied to position (chunk_index), not
    content — if upstream content shifts enough to change chunk boundaries,
    ids downstream of the shift legitimately change too, same as line numbers
    shifting after an edit.
    """

    return hashlib.sha256(f"{parent_document_id}:{strategy}:{chunk_index}".encode()).hexdigest()[
        :24
    ]


class Deduplicator:
    """Tracks content hashes seen so far *in one run* (ingestion or chunking) and
    reports which item first claimed a given hash. Seeding it from a manifest
    (see `ingestion/pipeline.py`) extends this across runs too.
    """

    def __init__(self) -> None:
        self._seen: dict[str, str] = {}

    def check(self, hash_: str, item_id: str) -> str | None:
        """Returns the id that first claimed `hash_`, if any (i.e. this is a
        duplicate); otherwise records `item_id` as the first claimant and
        returns None.
        """

        existing = self._seen.get(hash_)
        if existing is not None:
            return existing
        self._seen[hash_] = item_id
        return None
