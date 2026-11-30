"""Per-source ingestion manifest: what was ingested, with what hash, at what
revision, last seen when. This is what makes incremental sync real: an unchanged
`change_token` skips a fetch entirely; an unchanged `content_hash` (checked after
a fetch, as a fallback when a connector has no cheap `change_token`) skips
re-parsing and re-writing a document, but still updates `change_token` so the
fast path works again next run.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from agentforge.core.models import DocumentType


class ManifestEntry(BaseModel):
    relative_path: str
    content_hash: str
    change_token: str | None = None
    revision: str | None = None
    document_id: str
    document_type: DocumentType
    last_seen_at: datetime


class IngestionManifest(BaseModel):
    source_name: str
    entries: dict[str, ManifestEntry] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: Path, source_name: str) -> IngestionManifest:
        if path.exists():
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        return cls(source_name=source_name)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    def matches_change_token(self, relative_path: str, change_token: str | None) -> bool:
        if change_token is None:
            return False
        entry = self.entries.get(relative_path)
        return entry is not None and entry.change_token == change_token

    def matches_content_hash(self, relative_path: str, content_hash: str) -> bool:
        entry = self.entries.get(relative_path)
        return entry is not None and entry.content_hash == content_hash

    def update(self, entry: ManifestEntry) -> None:
        self.entries[entry.relative_path] = entry

    def missing_upstream(self, current_paths: set[str]) -> list[str]:
        """Paths this manifest knows about that are no longer discovered upstream
        (deleted at the source since the last run).
        """

        return sorted(p for p in self.entries if p not in current_paths)
