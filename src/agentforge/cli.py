"""Minimal CLI entry point: `agentforge version`, `agentforge healthcheck`,
`agentforge ingest {list-sources,run,stats}` for the Phase 1 ingestion pipeline,
and `agentforge chunks {list-strategies,run,analyze}` for the Phase 4 chunking
subsystem.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from agentforge import __version__
from agentforge.core.config import Settings, get_settings
from agentforge.core.health import timed_check_health
from agentforge.core.logging import configure_logging
from agentforge.ingestion.chunking.analysis import analyze_run, discover_runs
from agentforge.ingestion.chunking.pipeline import ChunkingPipeline
from agentforge.ingestion.chunking.registry import ALL_STRATEGY_NAMES
from agentforge.ingestion.config import IngestionConfig, SourceConfig, load_ingestion_config
from agentforge.ingestion.manifest import IngestionManifest
from agentforge.ingestion.pipeline import IngestionPipeline
from agentforge.ingestion.report import IngestionReport

DEFAULT_INGESTION_CONFIG = Path("configs/ingestion/sources.yaml")


def _cmd_version(_args: argparse.Namespace) -> int:
    print(f"agentforge {__version__}")
    return 0


def _cmd_healthcheck(_args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    report, seconds = timed_check_health(settings)
    payload = report.model_dump()
    payload["check_seconds"] = round(seconds, 4)
    print(json.dumps(payload, indent=2))
    return 0 if report.status == "ok" else 1


def _load_config(args: argparse.Namespace) -> IngestionConfig:
    return load_ingestion_config(Path(args.config))


def _cmd_ingest_list_sources(args: argparse.Namespace) -> int:
    config = _load_config(args)
    rows = [
        {
            "name": source.name,
            "connector_type": source.connector_type,
            "license": source.license,
            "max_items": source.max_items,
            "description": source.description,
        }
        for source in config.sources
    ]
    print(json.dumps(rows, indent=2))
    return 0


async def _run_source(source: SourceConfig, *, settings: Settings) -> IngestionReport:
    pipeline = IngestionPipeline(source, settings=settings)
    try:
        return await pipeline.run()
    finally:
        await pipeline.aclose()


def _cmd_ingest_run(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    config = _load_config(args)

    sources = config.sources if args.all else [config.get(args.source)]

    async def _run_all() -> list[IngestionReport]:
        return [await _run_source(source, settings=settings) for source in sources]

    reports = asyncio.run(_run_all())
    print(json.dumps([r.model_dump(mode="json") for r in reports], indent=2))
    return 1 if any(r.items_failed > 0 for r in reports) else 0


def _cmd_ingest_stats(args: argparse.Namespace) -> int:
    settings = get_settings()
    config = _load_config(args)
    source = config.get(args.source)

    processed_dir = settings.data_dir / "processed" / source.name
    manifest = IngestionManifest.load(processed_dir / "manifest.json", source.name)
    latest_report = IngestionReport.load_latest(processed_dir / "reports")
    all_reports = IngestionReport.load_all(processed_dir / "reports")

    by_type: dict[str, int] = {}
    for entry in manifest.entries.values():
        by_type[entry.document_type] = by_type.get(entry.document_type, 0) + 1

    payload = {
        "source": source.name,
        "documents_in_manifest": len(manifest.entries),
        "documents_by_type": by_type,
        "total_runs_recorded": len(all_reports),
        "latest_report": latest_report.model_dump(mode="json") if latest_report else None,
    }
    print(json.dumps(payload, indent=2))
    return 0


def _cmd_chunks_list_strategies(_args: argparse.Namespace) -> int:
    print(json.dumps(list(ALL_STRATEGY_NAMES), indent=2))
    return 0


def _cmd_chunks_run(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    pipeline = ChunkingPipeline(args.source, settings=settings)

    if args.compare:
        reports = pipeline.run_compare()
    elif args.strategy:
        reports = {args.strategy: pipeline.run(strategy=args.strategy)}
    else:
        reports = pipeline.run_default()

    print(json.dumps({s: r.model_dump(mode="json") for s, r in reports.items()}, indent=2))
    return 1 if any(r.errors for r in reports.values()) else 0


def _cmd_chunks_analyze(args: argparse.Namespace) -> int:
    settings = get_settings()
    runs = discover_runs(settings, source_name=args.source)
    results = [analyze_run(source, strategy, settings=settings) for source, strategy in runs]
    print(json.dumps(results, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentforge", description="AgentForge CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    version_parser = subparsers.add_parser("version", help="print the installed version")
    version_parser.set_defaults(func=_cmd_version)

    health_parser = subparsers.add_parser(
        "healthcheck", help="check configuration and optional infrastructure reachability"
    )
    health_parser.set_defaults(func=_cmd_healthcheck)

    ingest_parser = subparsers.add_parser("ingest", help="data ingestion pipeline (Phase 1)")
    ingest_subparsers = ingest_parser.add_subparsers(dest="ingest_command", required=True)

    list_sources_parser = ingest_subparsers.add_parser(
        "list-sources", help="list configured ingestion sources"
    )
    list_sources_parser.add_argument(
        "--config", default=str(DEFAULT_INGESTION_CONFIG), help="path to the ingestion config YAML"
    )
    list_sources_parser.set_defaults(func=_cmd_ingest_list_sources)

    run_parser = ingest_subparsers.add_parser("run", help="run ingestion for one or all sources")
    run_parser.add_argument(
        "source", nargs="?", default=None, help="source name, or omit with --all"
    )
    run_parser.add_argument("--all", action="store_true", help="run every configured source")
    run_parser.add_argument(
        "--config", default=str(DEFAULT_INGESTION_CONFIG), help="path to the ingestion config YAML"
    )
    run_parser.set_defaults(func=_cmd_ingest_run)

    stats_parser = ingest_subparsers.add_parser(
        "stats", help="show manifest + latest report stats for one source"
    )
    stats_parser.add_argument("source", help="source name")
    stats_parser.add_argument(
        "--config", default=str(DEFAULT_INGESTION_CONFIG), help="path to the ingestion config YAML"
    )
    stats_parser.set_defaults(func=_cmd_ingest_stats)

    chunks_parser = subparsers.add_parser("chunks", help="document chunking subsystem (Phase 4)")
    chunks_subparsers = chunks_parser.add_subparsers(dest="chunks_command", required=True)

    list_strategies_parser = chunks_subparsers.add_parser(
        "list-strategies", help="list every chunking strategy"
    )
    list_strategies_parser.set_defaults(func=_cmd_chunks_list_strategies)

    chunks_run_parser = chunks_subparsers.add_parser(
        "run", help="chunk one ingested source's documents"
    )
    chunks_run_parser.add_argument("source", help="source name (must already be ingested)")
    chunks_run_parser.add_argument(
        "--strategy", choices=ALL_STRATEGY_NAMES, default=None, help="run exactly one strategy"
    )
    chunks_run_parser.add_argument(
        "--compare",
        action="store_true",
        help="run every strategy applicable to each document, for comparison",
    )
    chunks_run_parser.set_defaults(func=_cmd_chunks_run)

    chunks_analyze_parser = chunks_subparsers.add_parser(
        "analyze", help="report stats over existing chunk runs"
    )
    chunks_analyze_parser.add_argument(
        "source", nargs="?", default=None, help="limit to one source; omit for every source found"
    )
    chunks_analyze_parser.set_defaults(func=_cmd_chunks_analyze)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if (
        getattr(args, "command", None) == "ingest"
        and getattr(args, "ingest_command", None) == "run"
        and not args.all
        and args.source is None
    ):
        parser.error("ingest run requires either a source name or --all")
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
