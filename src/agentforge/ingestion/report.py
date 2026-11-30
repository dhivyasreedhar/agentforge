"""Structured ingestion reports: one per pipeline run, persisted as JSON so
`agentforge ingest stats` can report real history, not just the last run's
in-memory numbers.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field


class IngestionReport(BaseModel):
    source_name: str
    started_at: datetime
    finished_at: datetime
    duration_seconds: float
    items_discovered: int
    items_fetched: int
    items_parsed: int
    items_skipped_unchanged: int
    items_deduplicated: int
    items_failed: int
    items_missing_upstream: int
    bytes_downloaded: int
    documents_path: str
    errors: list[str] = Field(default_factory=list)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> IngestionReport:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    @classmethod
    def load_latest(cls, reports_dir: Path) -> IngestionReport | None:
        if not reports_dir.exists():
            return None
        files = sorted(reports_dir.glob("*.json"))
        if not files:
            return None
        return cls.load(files[-1])

    @classmethod
    def load_all(cls, reports_dir: Path) -> list[IngestionReport]:
        if not reports_dir.exists():
            return []
        return [cls.load(f) for f in sorted(reports_dir.glob("*.json"))]
