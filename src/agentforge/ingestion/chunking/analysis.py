"""The chunking analysis report: total documents/chunks, token-length
distribution, duplicate rate, processing throughput, chunk size by document
type, and on-disk storage usage — read from whatever `(source, strategy)`
chunk runs already exist under `data/processed/*/chunks/*/`. This is the
"analysis script" the Phase 4 request asked for, exposed as a real CLI
command (`agentforge chunks analyze`) rather than a separate file, consistent
with how `agentforge ingest stats` already works.
"""

from __future__ import annotations

import statistics
from pathlib import Path
from typing import Any

from agentforge.core.config import Settings
from agentforge.core.models import Chunk, ChunkingStrategy
from agentforge.ingestion.chunking.report import ChunkingReport


def _percentile(sorted_values: list[int], fraction: float) -> float:
    if not sorted_values:
        return 0.0
    index = min(len(sorted_values) - 1, int(len(sorted_values) * fraction))
    return float(sorted_values[index])


def _load_chunks(chunks_path: Path) -> list[Chunk]:
    if not chunks_path.exists():
        return []
    with chunks_path.open(encoding="utf-8") as handle:
        return [Chunk.model_validate_json(line) for line in handle if line.strip()]


def analyze_run(
    source_name: str, strategy: ChunkingStrategy, *, settings: Settings
) -> dict[str, Any]:
    """Stats for one (source, strategy) run — the unit `agentforge chunks
    analyze` reports, and what gets aggregated across sources/strategies.
    """

    chunks_dir = settings.data_dir / "processed" / source_name / "chunks" / strategy
    report_path = chunks_dir / "report.json"
    chunks_path = chunks_dir / "chunks.jsonl"
    if not report_path.exists():
        return {}

    report = ChunkingReport.load(report_path)
    chunks = _load_chunks(chunks_path)

    token_counts = sorted(c.metadata.token_count for c in chunks)
    by_type: dict[str, list[int]] = {}
    for chunk in chunks:
        by_type.setdefault(chunk.metadata.document_type, []).append(chunk.metadata.token_count)

    total_before_dedup = report.chunks_produced + report.chunks_deduplicated
    duplicate_rate = report.chunks_deduplicated / total_before_dedup if total_before_dedup else 0.0

    return {
        "source": source_name,
        "strategy": strategy,
        "documents_processed": report.documents_processed,
        "documents_skipped_unsupported": report.documents_skipped_unsupported,
        "total_chunks": len(chunks),
        "duplicate_rate": round(duplicate_rate, 4),
        "duplicates_removed": report.chunks_deduplicated,
        "token_length": {
            "min": token_counts[0] if token_counts else 0,
            "max": token_counts[-1] if token_counts else 0,
            "mean": round(statistics.fmean(token_counts), 1) if token_counts else 0.0,
            "median": statistics.median(token_counts) if token_counts else 0,
            "p90": _percentile(token_counts, 0.90),
        },
        "chunk_size_by_document_type": {
            doc_type: {
                "count": len(counts),
                "mean_tokens": round(statistics.fmean(counts), 1),
                "median_tokens": statistics.median(counts),
            }
            for doc_type, counts in sorted(by_type.items())
        },
        "throughput": {
            "duration_seconds": round(report.duration_seconds, 4),
            "chunks_per_second": (
                round(len(chunks) / report.duration_seconds, 1)
                if report.duration_seconds > 0
                else None
            ),
            "documents_per_second": (
                round(report.documents_processed / report.duration_seconds, 2)
                if report.duration_seconds > 0
                else None
            ),
        },
        "storage": {
            "bytes_on_disk": report.bytes_written,
            "bytes_per_chunk": (round(report.bytes_written / len(chunks), 1) if chunks else 0.0),
        },
    }


def discover_runs(
    settings: Settings, *, source_name: str | None = None
) -> list[tuple[str, ChunkingStrategy]]:
    """Every `(source, strategy)` pair with a chunks.jsonl already on disk."""

    processed_root = settings.data_dir / "processed"
    if not processed_root.exists():
        return []

    runs: list[tuple[str, ChunkingStrategy]] = []
    sources = (
        [source_name]
        if source_name
        else sorted(p.name for p in processed_root.iterdir() if p.is_dir())
    )
    for source in sources:
        chunks_root = processed_root / source / "chunks"
        if not chunks_root.exists():
            continue
        for strategy_dir in sorted(chunks_root.iterdir()):
            if (strategy_dir / "chunks.jsonl").exists():
                runs.append((source, strategy_dir.name))  # type: ignore[arg-type]
    return runs
