"""Per-source ingestion checkpoint: when the pipeline last ran, how it ended, and
any connector-specific resume state. Separate from the manifest (which tracks
per-document state) — this tracks run-level state.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

CheckpointStatus = Literal["success", "partial", "failed"]


class IngestionCheckpoint(BaseModel):
    source_name: str
    last_run_at: datetime | None = None
    last_status: CheckpointStatus | None = None
    cursor: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def load(cls, path: Path, source_name: str) -> IngestionCheckpoint:
        if path.exists():
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        return cls(source_name=source_name)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(indent=2), encoding="utf-8")
