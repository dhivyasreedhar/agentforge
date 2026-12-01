"""Minimal CLI entry point: `agentforge version`, `agentforge healthcheck`,
`agentforge ingest {list-sources,run,stats}` for the Phase 1 ingestion pipeline,
`agentforge chunks {list-strategies,run,analyze}` for the Phase 4 chunking
subsystem, `agentforge kb {index,query,benchmark}` for the Phase 5 retrieval
infrastructure, and `agentforge tools {list,inspect,run}` for the Phase 2 universal
tool execution framework.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import resource
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from agentforge import __version__
from agentforge.core.config import Settings, get_settings
from agentforge.core.errors import ToolNotFoundError
from agentforge.core.health import timed_check_health
from agentforge.core.logging import configure_logging
from agentforge.core.models import RetrievalResult, ToolExecutionTrace, ToolInvocation, ToolResult
from agentforge.core.protocols import Retriever
from agentforge.ingestion.chunking.analysis import analyze_run, discover_runs
from agentforge.ingestion.chunking.pipeline import ChunkingPipeline
from agentforge.ingestion.chunking.registry import ALL_STRATEGY_NAMES
from agentforge.ingestion.config import IngestionConfig, SourceConfig, load_ingestion_config
from agentforge.ingestion.embedding.cache import EmbeddingCache
from agentforge.ingestion.embedding.indexer import Indexer
from agentforge.ingestion.embedding.providers import (
    LocalDenseEmbeddingProvider,
    LocalSparseEmbeddingProvider,
)
from agentforge.ingestion.embedding.qdrant_schema import get_async_qdrant_client, get_qdrant_client
from agentforge.ingestion.embedding.selection import list_ingested_sources, select_default_chunks
from agentforge.ingestion.manifest import IngestionManifest
from agentforge.ingestion.pipeline import IngestionPipeline
from agentforge.ingestion.report import IngestionReport
from agentforge.integrations.github_common import build_github_client
from agentforge.integrations.registry_setup import build_default_registry
from agentforge.retrieval.evaluation import EvalQuery, build_eval_report, load_eval_queries
from agentforge.retrieval.factory import build_retrieval_stack
from agentforge.tools.executor import ToolExecutor

DEFAULT_INGESTION_CONFIG = Path("configs/ingestion/sources.yaml")
DEFAULT_EVAL_CONFIG = Path("configs/eval/retrieval_queries.yaml")
_KB_STRATEGIES = ("dense", "sparse", "hybrid", "reranked", "query_decomposition", "multi_hop")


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


def _peak_memory_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024


def _cmd_kb_index(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    sources = list_ingested_sources(settings) if args.all else [args.source]

    client = get_qdrant_client(settings, local_path=args.qdrant_path)
    dense = LocalDenseEmbeddingProvider()
    sparse = LocalSparseEmbeddingProvider()
    cache = EmbeddingCache(settings.data_dir / "index" / "embedding_cache.db")
    indexer = Indexer(
        client=client,
        dense_provider=dense,
        sparse_provider=sparse,
        cache=cache,
        index_dir=settings.data_dir / "index",
    )

    reports = {}
    for source in sources:
        chunks = select_default_chunks(source, settings)
        reports[source] = asyncio.run(indexer.index(chunks)).model_dump(mode="json")

    client.close()
    cache.close()
    print(json.dumps(reports, indent=2))
    return 1 if any(r["errors"] for r in reports.values()) else 0


def _cmd_kb_query(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)

    async def _run() -> list[dict[str, object]]:
        client = get_async_qdrant_client(settings, local_path=args.qdrant_path)
        stack = build_retrieval_stack(client=client)
        try:
            if args.strategy == "dense":
                results = await stack.dense.retrieve(args.query, args.k)
            elif args.strategy == "sparse":
                results = await stack.sparse.retrieve(args.query, args.k)
            elif args.strategy == "hybrid":
                results = await stack.hybrid.retrieve(args.query, args.k)
            elif args.strategy == "reranked":
                results = await stack.reranked.retrieve(args.query, args.k)
            elif args.strategy == "parent_child":
                results = await stack.parent_child_for(args.source, settings).retrieve(
                    args.query, args.k
                )
            elif args.strategy == "query_decomposition":
                results = await stack.query_decomposition.retrieve(args.query, args.k)
            else:
                results = await stack.multi_hop.retrieve(args.query, args.k)
            return [r.model_dump(mode="json") for r in results]
        finally:
            await stack.aclose()

    results = asyncio.run(_run())
    print(json.dumps(results, indent=2))
    return 0


def _cmd_kb_benchmark(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    query_set = load_eval_queries(Path(args.eval_config))
    queries = query_set.for_source(args.source) if args.source else query_set.queries
    if not queries:
        print(json.dumps({"error": "no eval queries match the given source"}, indent=2))
        return 1

    async def _run() -> dict[str, dict[str, object]]:
        client = get_async_qdrant_client(settings, local_path=args.qdrant_path)
        stack = build_retrieval_stack(client=client)
        try:
            retrievers: dict[str, Retriever] = {
                "dense": stack.dense,
                "sparse": stack.sparse,
                "hybrid": stack.hybrid,
                "reranked": stack.reranked,
                "query_decomposition": stack.query_decomposition,
                "multi_hop": stack.multi_hop,
            }
            reports: dict[str, dict[str, object]] = {}
            for strategy_name in _KB_STRATEGIES:
                retriever = retrievers[strategy_name]
                per_query: list[tuple[EvalQuery, list[RetrievalResult], float]] = []
                for query in queries:
                    start = time.monotonic()
                    results = await retriever.retrieve(query.query, args.k)
                    latency_ms = (time.monotonic() - start) * 1000
                    per_query.append((query, results, latency_ms))

                report = build_eval_report(
                    strategy=strategy_name, k=args.k, per_query_results=per_query
                )
                reports[strategy_name] = report.model_dump(mode="json")
            return reports
        finally:
            await stack.aclose()

    start_wall = time.monotonic()
    reports = asyncio.run(_run())
    elapsed = time.monotonic() - start_wall

    print(
        json.dumps(
            {
                "queries_evaluated": len(queries),
                "total_benchmark_seconds": round(elapsed, 3),
                "peak_memory_mb": round(_peak_memory_mb(), 1),
                "reports": reports,
            },
            indent=2,
        )
    )
    return 0


def _cmd_tools_list(_args: argparse.Namespace) -> int:
    settings = get_settings()
    registry = build_default_registry(settings)
    definitions = sorted(registry.list_definitions(), key=lambda d: d.name)
    print(json.dumps([d.model_dump(mode="json") for d in definitions], indent=2))
    return 0


def _cmd_tools_inspect(args: argparse.Namespace) -> int:
    settings = get_settings()
    registry = build_default_registry(settings)
    try:
        definition = registry.get(args.name).definition
    except ToolNotFoundError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(json.dumps(definition.model_dump(mode="json"), indent=2))
    return 0


async def _run_tool(args: argparse.Namespace) -> tuple[ToolResult, list[ToolExecutionTrace]]:
    settings = get_settings()
    client = build_github_client(settings)
    try:
        registry = build_default_registry(settings, github_client=client)
        executor = ToolExecutor(registry)
        arguments = json.loads(args.args) if args.args else {}
        invocation = ToolInvocation(
            invocation_id=str(uuid4()),
            tool_name=args.name,
            arguments=arguments,
            idempotency_key=args.idempotency_key,
            pre_approved=args.approve,
            requested_at=datetime.now(UTC),
        )
        result = await executor.execute(invocation)
        traces = executor.store.get_traces(invocation.invocation_id)
        return result, traces
    finally:
        await client.aclose()


def _cmd_tools_run(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    try:
        result, traces = asyncio.run(_run_tool(args))
    except ToolNotFoundError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(
        json.dumps(
            {
                "result": result.model_dump(mode="json"),
                "traces": [t.model_dump(mode="json") for t in traces],
            },
            indent=2,
        )
    )
    return 0 if result.ok else 1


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

    kb_parser = subparsers.add_parser("kb", help="retrieval knowledge base (Phase 5)")
    kb_subparsers = kb_parser.add_subparsers(dest="kb_command", required=True)

    kb_index_parser = kb_subparsers.add_parser(
        "index", help="embed and index one or all ingested sources' default-strategy chunks"
    )
    kb_index_parser.add_argument(
        "source", nargs="?", default=None, help="source name, or omit with --all"
    )
    kb_index_parser.add_argument("--all", action="store_true", help="index every ingested source")
    kb_index_parser.add_argument(
        "--qdrant-path",
        default=None,
        help="embedded local Qdrant path instead of QDRANT_URL (tests/offline use)",
    )
    kb_index_parser.set_defaults(func=_cmd_kb_index)

    kb_query_parser = kb_subparsers.add_parser("query", help="run one query against the index")
    kb_query_parser.add_argument("source", help="source name (used by parent_child only)")
    kb_query_parser.add_argument("query", help="the query text")
    kb_query_parser.add_argument(
        "--strategy",
        choices=(*_KB_STRATEGIES, "parent_child"),
        default="hybrid",
    )
    kb_query_parser.add_argument("--k", type=int, default=10)
    kb_query_parser.add_argument("--qdrant-path", default=None)
    kb_query_parser.set_defaults(func=_cmd_kb_query)

    kb_benchmark_parser = kb_subparsers.add_parser(
        "benchmark", help="Recall@K/MRR/nDCG/latency across dense/sparse/hybrid/reranked etc."
    )
    kb_benchmark_parser.add_argument(
        "source", nargs="?", default=None, help="limit to one source's eval queries"
    )
    kb_benchmark_parser.add_argument("--k", type=int, default=5)
    kb_benchmark_parser.add_argument("--eval-config", default=str(DEFAULT_EVAL_CONFIG))
    kb_benchmark_parser.add_argument("--qdrant-path", default=None)
    kb_benchmark_parser.set_defaults(func=_cmd_kb_benchmark)

    tools_parser = subparsers.add_parser(
        "tools", help="universal tool execution framework (Phase 2)"
    )
    tools_subparsers = tools_parser.add_subparsers(dest="tools_command", required=True)

    tools_list_parser = tools_subparsers.add_parser("list", help="list every registered tool")
    tools_list_parser.set_defaults(func=_cmd_tools_list)

    tools_inspect_parser = tools_subparsers.add_parser(
        "inspect", help="show one tool's full definition, including its JSON schemas"
    )
    tools_inspect_parser.add_argument("name", help="tool name")
    tools_inspect_parser.set_defaults(func=_cmd_tools_inspect)

    tools_run_parser = tools_subparsers.add_parser("run", help="execute one registered tool")
    tools_run_parser.add_argument("name", help="tool name")
    tools_run_parser.add_argument("--args", default=None, help="JSON object of arguments")
    tools_run_parser.add_argument("--idempotency-key", dest="idempotency_key", default=None)
    tools_run_parser.add_argument(
        "--approve", action="store_true", help="mark this invocation as pre-approved"
    )
    tools_run_parser.set_defaults(func=_cmd_tools_run)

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
    if (
        getattr(args, "command", None) == "kb"
        and getattr(args, "kb_command", None) == "index"
        and not args.all
        and args.source is None
    ):
        parser.error("kb index requires either a source name or --all")
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
