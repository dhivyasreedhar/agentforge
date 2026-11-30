"""Structured chunking reports: one per (source, strategy) run."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from agentforge.core.models import ChunkingStrategy


class ChunkingReport(BaseModel):
    source_name: str
    strategy: ChunkingStrategy
    started_at_iso: str
    finished_at_iso: str
    duration_seconds: float
    documents_processed: int
    documents_skipped_unsupported: int
    chunks_produced: int
    chunks_deduplicated: int
    chunks_filtered: int
    total_tokens: int
    bytes_written: int
    chunks_path: str
    errors: list[str] = Field(default_factory=list)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> ChunkingReport:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    @classmethod
    def load_all(cls, reports_dir: Path) -> list[ChunkingReport]:
        if not reports_dir.exists():
            return []
        return [cls.load(f) for f in sorted(reports_dir.glob("*.json"))]
