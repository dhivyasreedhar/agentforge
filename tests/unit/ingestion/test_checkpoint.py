from __future__ import annotations

from pathlib import Path

from agentforge.ingestion.checkpoint import IngestionCheckpoint


def test_load_missing_checkpoint_returns_fresh_defaults(tmp_path: Path) -> None:
    checkpoint = IngestionCheckpoint.load(tmp_path / "checkpoint.json", "my-source")
    assert checkpoint.source_name == "my-source"
    assert checkpoint.last_run_at is None
    assert checkpoint.last_status is None


def test_save_and_reload_round_trips(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    checkpoint = IngestionCheckpoint(source_name="s")
    checkpoint.last_status = "success"
    checkpoint.last_run_at = datetime.now(UTC)
    checkpoint.cursor = {"page": 2}
    path = tmp_path / "checkpoint.json"
    checkpoint.save(path)

    reloaded = IngestionCheckpoint.load(path, "s")
    assert reloaded.last_status == "success"
    assert reloaded.cursor == {"page": 2}
