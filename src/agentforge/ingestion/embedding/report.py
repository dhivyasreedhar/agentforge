"""Structured indexing reports — real numbers from a real indexing run:
throughput, cache hit rate, and peak memory, not estimated."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field


class IndexingReport(BaseModel):
    started_at_iso: str
    finished_at_iso: str
    duration_seconds: float
    chunks_discovered: int
    chunks_embedded: int
    chunks_skipped_unchanged: int
    chunks_upserted: int
    embedding_cache_hits: int
    embedding_cache_misses: int
    peak_memory_mb: float
    errors: list[str] = Field(default_factory=list)

    @property
    def chunks_per_second(self) -> float | None:
        if self.duration_seconds <= 0:
            return None
        return round(self.chunks_upserted / self.duration_seconds, 2)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> IndexingReport:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))
