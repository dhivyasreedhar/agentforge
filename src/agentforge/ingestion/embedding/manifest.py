"""Incremental indexing state + index version tracking. Same pattern as
`ingestion.manifest`/`ingestion.chunking`'s reports: a local JSON file tracking
what's already indexed, so re-indexing skips unchanged chunks instead of
re-embedding + re-upserting everything every time.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field


class IndexManifestEntry(BaseModel):
    chunk_id: str
    content_hash: str
    indexed_at: datetime


class IndexManifest(BaseModel):
    entries: dict[str, IndexManifestEntry] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> IndexManifest:
        if path.exists():
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        return cls()

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    def is_unchanged(self, chunk_id: str, content_hash: str) -> bool:
        entry = self.entries.get(chunk_id)
        return entry is not None and entry.content_hash == content_hash

    def update(self, entry: IndexManifestEntry) -> None:
        self.entries[entry.chunk_id] = entry

    def missing_from(self, current_chunk_ids: set[str]) -> list[str]:
        return sorted(cid for cid in self.entries if cid not in current_chunk_ids)


class IndexVersion(BaseModel):
    """What the index was built with — a mismatch (e.g. the embedding model
    changed) means old vectors are not comparable to new ones and the index
    needs a full rebuild, not an incremental update. Surfaced, never silently
    ignored (see `indexer.py`).
    """

    dense_model: str
    dense_dimensions: int
    sparse_model: str
    chunking_strategies_included: list[str]
    created_at: datetime

    @classmethod
    def load(cls, path: Path) -> IndexVersion | None:
        if not path.exists():
            return None
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    def is_compatible_with(self, other: IndexVersion) -> bool:
        return (
            self.dense_model == other.dense_model
            and self.dense_dimensions == other.dense_dimensions
            and self.sparse_model == other.sparse_model
        )
