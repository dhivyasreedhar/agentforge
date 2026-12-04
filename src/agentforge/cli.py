"""CLI entry point: `agentforge version`, `agentforge healthcheck`,
`agentforge ingest {list-sources,run,stats}` for the ingestion pipeline,
`agentforge chunks {list-strategies,run,analyze}` for the chunking subsystem,
`agentforge kb {index,query,benchmark}` for the retrieval infrastructure,
`agentforge tools {list,inspect,run}` for the universal tool execution framework,
`agentforge models {list,inspect,run,compare}` for the model inference gateway,
`agentforge agent {run,run-workflow,status,events,resume,cancel,approve}` for the
stateful multi-step agent reasoning and execution engine,
`agentforge memory {write,query,list,inspect,delete,stats}` for the memory &
context management subsystem, `agentforge otel-demo`/`agentforge scenarios` for
the OTel Demo reference application and its fault-injection golden scenarios, and
`agentforge evaluate`/`agentforge replay` for the evaluation harness.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import resource
import subprocess
import sys
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx

from agentforge import __version__
from agentforge.agents import sdk as agent_sdk
from agentforge.agents.workflows import (
    build_docs_investigation_task,
    build_github_issue_investigation_task,
    build_incident_investigation_task,
    build_multi_source_qa_task,
)
from agentforge.core.config import Settings, get_settings
from agentforge.core.errors import (
    AgentForgeError,
    MemoryWriteRejectedError,
    ModelNotFoundError,
    ModelProviderError,
    PersistenceError,
    ToolNotFoundError,
)
from agentforge.core.health import timed_check_health
from agentforge.core.logging import configure_logging
from agentforge.core.models import (
    AgentTask,
    Budget,
    CompletionMessage,
    CompletionRequest,
    ExecutionResult,
    MemoryKind,
    MemoryQuery,
    ModelToolSpec,
    RetrievalResult,
    StructuredOutputSpec,
    ToolExecutionTrace,
    ToolInvocation,
    ToolResult,
)
from agentforge.core.protocols import BudgetController, ModelProvider, Retriever
from agentforge.evaluation.policies import BUDGET_POLICY_NAMES, build_budget_controller
from agentforge.evaluation.regression_store import PostgresEvaluationStore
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
from agentforge.memory.factory import build_memory_manager
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.comparison import (
    ComparisonResult,
    load_comparison_tasks,
    run_comparison_suite,
)
from agentforge.models.gateway import ModelGateway
from agentforge.models.providers.anthropic import AnthropicProvider, build_anthropic_client
from agentforge.models.providers.local_openai_compatible import (
    LocalOpenAICompatibleProvider,
    build_local_model_client,
)
from agentforge.models.providers.openai import OpenAIProvider, build_openai_client
from agentforge.observability.live import build_redis_on_event
from agentforge.observability.redis_bus import RedisEventBus
from agentforge.observability.replay import build_timeline
from agentforge.retrieval.evaluation import EvalQuery, build_eval_report, load_eval_queries
from agentforge.retrieval.factory import build_retrieval_stack
from agentforge.scenarios.definitions import SCENARIOS_BY_ID
from agentforge.scenarios.fault_injector import FaultInjector
from agentforge.scenarios.harness import run_golden_scenario, score_scenario_run
from agentforge.tools.executor import ToolExecutor

DEFAULT_INGESTION_CONFIG = Path("configs/ingestion/sources.yaml")
DEFAULT_EVAL_CONFIG = Path("configs/eval/retrieval_queries.yaml")
DEFAULT_MODEL_REGISTRY_CONFIG = Path("configs/models/registry.yaml")
DEFAULT_MODEL_COMPARISON_CONFIG = Path("configs/eval/model_comparison_tasks.yaml")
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


def _build_model_gateway(settings: Settings) -> tuple[ModelGateway, list[httpx.AsyncClient]]:
    registry = ModelCapabilityRegistry.from_yaml(DEFAULT_MODEL_REGISTRY_CONFIG)
    openai_client = build_openai_client(settings)
    anthropic_client = build_anthropic_client(settings)
    local_client = build_local_model_client(settings)
    providers: dict[str, ModelProvider] = {
        "openai": OpenAIProvider(client=openai_client, registry=registry),
        "anthropic": AnthropicProvider(client=anthropic_client, registry=registry),
        "local": LocalOpenAICompatibleProvider(client=local_client, registry=registry),
    }
    gateway = ModelGateway(providers, registry)
    return gateway, [openai_client, anthropic_client, local_client]


def _cmd_models_list(_args: argparse.Namespace) -> int:
    registry = ModelCapabilityRegistry.from_yaml(DEFAULT_MODEL_REGISTRY_CONFIG)
    models = sorted(registry.list_models(), key=lambda m: m.model_id)
    print(json.dumps([m.model_dump(mode="json") for m in models], indent=2))
    return 0


def _cmd_models_inspect(args: argparse.Namespace) -> int:
    registry = ModelCapabilityRegistry.from_yaml(DEFAULT_MODEL_REGISTRY_CONFIG)
    try:
        capabilities = registry.get(args.model_id)
    except ModelNotFoundError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(json.dumps(capabilities.model_dump(mode="json"), indent=2))
    return 0


async def _run_model(args: argparse.Namespace) -> dict[str, object]:
    settings = get_settings()
    gateway, clients = _build_model_gateway(settings)
    try:
        messages: list[CompletionMessage] = []
        if args.system:
            messages.append(CompletionMessage(role="system", content=args.system))
        messages.append(CompletionMessage(role="user", content=args.message))
        tools = (
            [ModelToolSpec.model_validate(t) for t in json.loads(args.tools_json)]
            if args.tools_json
            else []
        )
        response_format = (
            StructuredOutputSpec(json_schema=json.loads(args.json_schema))
            if args.json_schema
            else None
        )
        request = CompletionRequest(
            messages=messages,
            model_id=args.model_id,
            max_tokens=args.max_tokens,
            tools=tools,
            response_format=response_format,
        )
        if args.stream:
            chunks = [chunk.model_dump(mode="json") async for chunk in gateway.stream(request)]
            return {"chunks": chunks}
        response = await gateway.complete(request)
        return {"response": response.model_dump(mode="json")}
    finally:
        for client in clients:
            await client.aclose()


def _cmd_models_run(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    try:
        result = asyncio.run(_run_model(args))
    except ModelProviderError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0


async def _run_compare(args: argparse.Namespace) -> dict[str, list[ComparisonResult]]:
    settings = get_settings()
    gateway, clients = _build_model_gateway(settings)
    try:
        registry = ModelCapabilityRegistry.from_yaml(DEFAULT_MODEL_REGISTRY_CONFIG)
        tasks = load_comparison_tasks(Path(args.tasks_config))
        model_ids = args.models or [m.model_id for m in registry.list_models()]
        return {
            model_id: await run_comparison_suite(gateway, model_id, tasks) for model_id in model_ids
        }
    finally:
        for client in clients:
            await client.aclose()


def _cmd_models_compare(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings)
    results = asyncio.run(_run_compare(args))
    payload = {
        model_id: [r.model_dump(mode="json") for r in model_results]
        for model_id, model_results in results.items()
    }
    print(json.dumps(payload, indent=2))
    any_errors = any(
        r.error is not None for model_results in results.values() for r in model_results
    )
    return 1 if any_errors else 0


def _agent_budget_from_args(args: argparse.Namespace) -> Budget:
    return Budget(
        total_tokens=args.max_tokens_budget,
        total_usd=Decimal(str(args.max_usd_budget)),
        total_seconds=args.max_seconds_budget,
        max_steps=args.max_steps,
    )


async def _run_agent_task_streaming(
    task: AgentTask,
    *,
    scenario_id: str | None = None,
    budget_controller: BudgetController | None = None,
) -> ExecutionResult:
    """Runs a task via `agent_sdk.run_agent_task`, publishing every `ExecutionEvent`
    to Redis (observability's event bus) when `settings.redis_url` is configured —
    unchanged, silent no-op otherwise.
    """

    settings = get_settings()
    if settings.redis_url is None:
        return await agent_sdk.run_agent_task(
            task, scenario_id=scenario_id, budget_controller=budget_controller
        )

    bus = RedisEventBus(str(settings.redis_url))
    try:
        return await agent_sdk.run_agent_task(
            task,
            scenario_id=scenario_id,
            on_event=build_redis_on_event(bus),
            budget_controller=budget_controller,
        )
    finally:
        await bus.aclose()


def _cmd_agent_run(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    task = AgentTask(
        task_id=str(uuid4()),
        goal=args.goal,
        strategy=args.strategy,
        budget=_agent_budget_from_args(args),
        model_id=args.model_id,
        max_replan_rounds=args.max_replan_rounds,
        created_at=datetime.now(UTC),
    )
    budget_controller = _build_budget_controller(args.budget_policy)
    result = asyncio.run(_run_agent_task_streaming(task, budget_controller=budget_controller))
    print(json.dumps(result.model_dump(mode="json"), indent=2))
    return 0 if result.status == "done" else 1


def _cmd_agent_run_workflow(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    budget = _agent_budget_from_args(args)
    if args.workflow == "docs-investigation":
        task = build_docs_investigation_task(
            args.question,
            model_id=args.model_id,
            strategy=args.strategy,
            budget=budget,
            max_replan_rounds=args.max_replan_rounds,
        )
    elif args.workflow == "github-issue":
        task = build_github_issue_investigation_task(
            args.owner,
            args.repo,
            args.issue_number,
            model_id=args.model_id,
            strategy=args.strategy,
            budget=budget,
            max_replan_rounds=args.max_replan_rounds,
        )
    elif args.workflow == "incident":
        task = build_incident_investigation_task(
            args.symptom,
            model_id=args.model_id,
            scenario_id=args.scenario_id,
            strategy=args.strategy,
            budget=budget,
            max_replan_rounds=args.max_replan_rounds,
        )
    else:
        task = build_multi_source_qa_task(
            args.question,
            model_id=args.model_id,
            strategy=args.strategy,
            budget=budget,
            max_replan_rounds=args.max_replan_rounds,
        )
    scenario_id = getattr(args, "scenario_id", None)
    budget_controller = _build_budget_controller(args.budget_policy)
    result = asyncio.run(
        _run_agent_task_streaming(
            task, scenario_id=scenario_id, budget_controller=budget_controller
        )
    )
    print(json.dumps(result.model_dump(mode="json"), indent=2))
    return 0 if result.status == "done" else 1


def _cmd_agent_status(args: argparse.Namespace) -> int:
    state = asyncio.run(agent_sdk.get_task_status(args.task_id))
    if state is None:
        print(json.dumps({"error": f"no checkpointed state for task {args.task_id!r}"}, indent=2))
        return 1
    print(json.dumps(state.model_dump(mode="json"), indent=2))
    return 0


def _cmd_agent_events(args: argparse.Namespace) -> int:
    events = asyncio.run(agent_sdk.get_task_events(args.task_id))
    print(json.dumps([e.model_dump(mode="json") for e in events], indent=2))
    return 0


def _cmd_agent_replay(args: argparse.Namespace) -> int:
    """Reconstructs a task's timeline from the checkpointed event log alone (an
    observability feature) — the same data `agent events` prints as raw JSON,
    rendered as one line per event in order.
    """
    events = asyncio.run(agent_sdk.get_task_events(args.task_id))
    if not events:
        print(json.dumps({"error": f"no events recorded for task {args.task_id!r}"}, indent=2))
        return 1
    for line in build_timeline(events):
        print(line)
    return 0


def _cmd_agent_resume(args: argparse.Namespace) -> int:
    try:
        result = asyncio.run(agent_sdk.resume_agent_task(args.task_id))
    except PersistenceError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result.model_dump(mode="json"), indent=2))
    return 0 if result.status == "done" else 1


def _cmd_agent_cancel(args: argparse.Namespace) -> int:
    try:
        state = asyncio.run(agent_sdk.cancel_agent_task(args.task_id))
    except PersistenceError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(json.dumps(state.model_dump(mode="json"), indent=2))
    return 0


def _cmd_agent_approve(args: argparse.Namespace) -> int:
    try:
        result = asyncio.run(agent_sdk.approve_step(args.task_id))
    except PersistenceError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result.model_dump(mode="json"), indent=2))
    return 0 if result.status == "done" else 1


def _cmd_agent_reject(args: argparse.Namespace) -> int:
    try:
        state = asyncio.run(agent_sdk.reject_step(args.task_id))
    except PersistenceError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(json.dumps(state.model_dump(mode="json"), indent=2))
    return 0


def _add_agent_task_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--strategy",
        choices=("react", "plan_and_execute", "planner_executor_verifier"),
        default="planner_executor_verifier",
    )
    parser.add_argument("--max-tokens-budget", dest="max_tokens_budget", type=int, default=200_000)
    parser.add_argument("--max-usd-budget", dest="max_usd_budget", type=float, default=2.0)
    parser.add_argument(
        "--max-seconds-budget", dest="max_seconds_budget", type=float, default=600.0
    )
    parser.add_argument("--max-steps", dest="max_steps", type=int, default=20)
    parser.add_argument("--max-replan-rounds", dest="max_replan_rounds", type=int, default=3)
    parser.add_argument(
        "--budget-policy",
        dest="budget_policy",
        choices=BUDGET_POLICY_NAMES,
        default="none",
        help="adaptive budget-aware execution policy; 'none' (default) "
        "reproduces every strategy's fixed-budget behavior unchanged",
    )


def _build_budget_controller(policy_name: str) -> BudgetController | None:
    registry = ModelCapabilityRegistry.from_yaml(agent_sdk.DEFAULT_MODEL_REGISTRY_CONFIG)
    return build_budget_controller(policy_name, registry)


async def _run_memory_write(args: argparse.Namespace) -> dict[str, object]:
    source_refs = args.source_refs.split(",") if args.source_refs else []
    async with build_memory_manager(get_settings()) as manager:
        if args.kind == "semantic":
            record = await manager.semantic.write_fact(
                content=args.content,
                confidence=args.confidence,
                source_refs=source_refs,
                task_id=args.task_id,
                tenant_id=args.tenant_id,
            )
        elif args.kind == "procedural":
            steps = args.steps.split(",") if args.steps else []
            record = await manager.procedural.write_workflow(
                task_status="done",
                goal=args.goal or "",
                description=args.content,
                steps=steps,
                confidence=args.confidence,
                source_refs=source_refs,
                tenant_id=args.tenant_id,
            )
        elif args.kind == "working":
            record = await manager.working.put(
                task_id=args.task_id or "",
                key=args.key or "value",
                value=args.content,
                source_refs=source_refs,
                tenant_id=args.tenant_id,
            )
        elif args.kind == "session":
            record = await manager.session.append_turn(
                session_id=args.session_id or "",
                role=args.role or "user",
                content=args.content,
                task_id=args.task_id,
                tenant_id=args.tenant_id,
            )
        else:
            record = await manager.episodic.write_summary(
                task_id=args.task_id or "",
                goal=args.goal or "",
                summary=args.content,
                status=args.status or "done",
                source_refs=source_refs,
                tenant_id=args.tenant_id,
            )
        return record.model_dump(mode="json")


def _cmd_memory_write(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    try:
        result = asyncio.run(_run_memory_write(args))
    except MemoryWriteRejectedError as exc:
        print(json.dumps({"error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0


async def _run_memory_query(args: argparse.Namespace) -> list[dict[str, object]]:
    async with build_memory_manager(get_settings()) as manager:
        if args.kind == "semantic":
            records = await manager.semantic.query(args.text, tenant_id=args.tenant_id, k=args.k)
        elif args.kind == "procedural":
            records = await manager.procedural.query(args.text, tenant_id=args.tenant_id, k=args.k)
        else:
            records = await manager.episodic.query_similar(
                args.text, tenant_id=args.tenant_id, k=args.k
            )
        return [r.model_dump(mode="json") for r in records]


def _cmd_memory_query(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    results = asyncio.run(_run_memory_query(args))
    print(json.dumps(results, indent=2))
    return 0


async def _run_memory_list(args: argparse.Namespace) -> list[dict[str, object]]:
    query = MemoryQuery(
        kind=args.kind,
        task_id=args.task_id,
        session_id=args.session_id,
        tenant_id=args.tenant_id,
        k=args.k,
        include_expired=args.include_expired,
    )
    async with build_memory_manager(get_settings()) as manager:
        records = await manager.store.query(query)
        return [r.model_dump(mode="json") for r in records]


def _cmd_memory_list(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    results = asyncio.run(_run_memory_list(args))
    print(json.dumps(results, indent=2))
    return 0


async def _run_memory_inspect(args: argparse.Namespace) -> dict[str, object] | None:
    async with build_memory_manager(get_settings()) as manager:
        record = await manager.get(args.record_id, tenant_id=args.tenant_id)
        return record.model_dump(mode="json") if record is not None else None


def _cmd_memory_inspect(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    result = asyncio.run(_run_memory_inspect(args))
    if result is None:
        print(json.dumps({"error": f"no memory record {args.record_id!r} found"}, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0


async def _run_memory_delete(args: argparse.Namespace) -> dict[str, object] | None:
    async with build_memory_manager(get_settings()) as manager:
        if args.yes:
            record = await manager.delete(args.record_id, tenant_id=args.tenant_id)
        else:
            record = await manager.get(args.record_id, tenant_id=args.tenant_id)
        return record.model_dump(mode="json") if record is not None else None


def _cmd_memory_delete(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    result = asyncio.run(_run_memory_delete(args))
    if result is None:
        print(json.dumps({"error": f"no memory record {args.record_id!r} found"}, indent=2))
        return 1
    if not args.yes:
        print(
            json.dumps({"would_delete": result, "note": "pass --yes to actually delete"}, indent=2)
        )
        return 1
    print(json.dumps({"deleted": result}, indent=2))
    return 0


async def _run_memory_stats(args: argparse.Namespace) -> dict[str, int]:
    kinds: tuple[MemoryKind, ...] = (
        "working",
        "session",
        "episodic",
        "semantic",
        "procedural",
    )
    async with build_memory_manager(get_settings()) as manager:
        counts: dict[str, int] = {}
        for kind in kinds:
            records = await manager.store.query(
                MemoryQuery(kind=kind, tenant_id=args.tenant_id, k=10_000)
            )
            counts[kind] = len(records)
        return counts


def _cmd_memory_stats(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    result = asyncio.run(_run_memory_stats(args))
    print(json.dumps(result, indent=2))
    return 0


def _otel_demo_script() -> Path:
    return Path(__file__).resolve().parents[2] / "scripts" / "otel_demo.sh"


def _cmd_otel_demo(args: argparse.Namespace) -> int:
    result = subprocess.run(["bash", str(_otel_demo_script()), args.otel_demo_command], check=False)
    return result.returncode


def _cmd_scenarios_list(args: argparse.Namespace) -> int:
    print(json.dumps([s.model_dump(mode="json") for s in SCENARIOS_BY_ID.values()], indent=2))
    return 0


async def _run_scenarios_run(args: argparse.Namespace) -> dict[str, object]:
    settings = get_settings()
    record, _task_id, result = await run_golden_scenario(
        args.scenario_id, settings=settings, model_id=args.model_id
    )
    return {
        "record": record.model_dump(mode="json"),
        "investigation": result.model_dump(mode="json"),
    }


def _cmd_scenarios_run(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    if args.scenario_id not in SCENARIOS_BY_ID:
        print(json.dumps({"error": f"unknown scenario_id {args.scenario_id!r}"}, indent=2))
        return 1
    result = asyncio.run(_run_scenarios_run(args))
    print(json.dumps(result, indent=2))
    return 0


async def _run_scenarios_restore(args: argparse.Namespace) -> dict[str, object]:
    settings = get_settings()
    scenario = SCENARIOS_BY_ID[args.scenario_id]
    ofrep = httpx.AsyncClient(base_url=str(settings.otel_demo_flagd_ofrep_url), timeout=15.0)
    injector = FaultInjector(
        flagd_config_path=settings.otel_demo_flagd_config_path, ofrep_client=ofrep
    )
    try:
        record = await injector.restore(scenario)
    finally:
        await ofrep.aclose()
    return record.model_dump(mode="json")


def _cmd_scenarios_restore(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    if args.scenario_id not in SCENARIOS_BY_ID:
        print(json.dumps({"error": f"unknown scenario_id {args.scenario_id!r}"}, indent=2))
        return 1
    result = asyncio.run(_run_scenarios_restore(args))
    print(json.dumps(result, indent=2))
    return 0 if result["restoration_status"] == "restored" else 1


async def _run_evaluate_run_scenarios(args: argparse.Namespace) -> list[dict[str, object]]:
    """Scores one or all of the OTel Demo reference application's golden scenarios
    (the evaluation harness) — real
    `AffectedServiceMatch`/`RootCauseKeywordMatch`/`Cost`/`Latency` metrics against a
    real investigation run, stored into `evaluation_runs` for regression tracking
    when `settings.database_url` is configured (skipped otherwise, same optional-
    infra posture as every other Postgres-backed feature in this project).
    """

    settings = get_settings()
    scenario_ids = [args.scenario_id] if args.scenario_id else list(SCENARIOS_BY_ID)

    eval_store: PostgresEvaluationStore | None = None
    if settings.database_url is not None:
        eval_store = PostgresEvaluationStore(str(settings.database_url))
        await eval_store.connect()

    reports: list[dict[str, object]] = []
    try:
        for scenario_id in scenario_ids:
            try:
                _record, task_id, result = await run_golden_scenario(
                    scenario_id, settings=settings, model_id=args.model_id
                )
            except (AgentForgeError, TimeoutError) as exc:
                # A named, already-documented failure mode (e.g. llama3.2:3b's own
                # planning-reliability limitation, see docs/OTEL_DEMO.md) — reported
                # as a scored miss for this one scenario rather than losing every
                # other scenario's results in the same batch. `run_golden_scenario`'s
                # own `finally` already guaranteed the fault was restored and the
                # experiment record was logged before this exception reached here.
                # `TimeoutError` is caught alongside `AgentForgeError` deliberately:
                # it's a bare builtin (raised by `models.gateway.ModelGateway.
                # _run_with_retry` once retries are exhausted), not a subclass, but
                # is just as much an expected, already-documented failure mode for
                # the local `llama3.2:3b` model under load as a `PlanningError` is —
                # see the Ollama limitations note in docs/OTEL_DEMO.md.
                reports.append(
                    {
                        "scenario_id": scenario_id,
                        "task_id": None,
                        "status": "error",
                        "error": str(exc),
                        "metrics": [],
                    }
                )
                continue

            metrics = await score_scenario_run(task_id, scenario_id, eval_store=eval_store)
            reports.append(
                {
                    "scenario_id": scenario_id,
                    "task_id": task_id,
                    "status": result.status,
                    "metrics": [m.model_dump(mode="json") for m in metrics],
                }
            )
    finally:
        if eval_store is not None:
            await eval_store.aclose()
    return reports


def _cmd_evaluate_run_scenarios(args: argparse.Namespace) -> int:
    configure_logging(get_settings())
    if args.scenario_id is not None and args.scenario_id not in SCENARIOS_BY_ID:
        print(json.dumps({"error": f"unknown scenario_id {args.scenario_id!r}"}, indent=2))
        return 1
    reports = asyncio.run(_run_evaluate_run_scenarios(args))
    print(json.dumps(reports, indent=2))
    return 0 if all(r["status"] == "done" for r in reports) else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agentforge", description="AgentForge CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    version_parser = subparsers.add_parser("version", help="print the installed version")
    version_parser.set_defaults(func=_cmd_version)

    health_parser = subparsers.add_parser(
        "healthcheck", help="check configuration and optional infrastructure reachability"
    )
    health_parser.set_defaults(func=_cmd_healthcheck)

    ingest_parser = subparsers.add_parser("ingest", help="data ingestion pipeline")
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

    chunks_parser = subparsers.add_parser("chunks", help="document chunking subsystem")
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

    kb_parser = subparsers.add_parser("kb", help="retrieval knowledge base")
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

    tools_parser = subparsers.add_parser("tools", help="universal tool execution framework")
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

    models_parser = subparsers.add_parser(
        "models", help="provider-independent model inference gateway"
    )
    models_subparsers = models_parser.add_subparsers(dest="models_command", required=True)

    models_list_parser = models_subparsers.add_parser(
        "list", help="list every model in the capability registry"
    )
    models_list_parser.set_defaults(func=_cmd_models_list)

    models_inspect_parser = models_subparsers.add_parser(
        "inspect", help="show one model's full capability record"
    )
    models_inspect_parser.add_argument("model_id", help="model_id as it appears in the registry")
    models_inspect_parser.set_defaults(func=_cmd_models_inspect)

    models_run_parser = models_subparsers.add_parser(
        "run", help="run one completion through the Gateway"
    )
    models_run_parser.add_argument("model_id", help="model_id as it appears in the registry")
    models_run_parser.add_argument("message", help="the user message")
    models_run_parser.add_argument("--system", default=None, help="an optional system message")
    models_run_parser.add_argument("--max-tokens", dest="max_tokens", type=int, default=None)
    models_run_parser.add_argument("--stream", action="store_true", help="stream the response")
    models_run_parser.add_argument(
        "--tools-json", dest="tools_json", default=None, help="JSON array of ModelToolSpec objects"
    )
    models_run_parser.add_argument(
        "--json-schema",
        dest="json_schema",
        default=None,
        help="JSON Schema to request structured output",
    )
    models_run_parser.set_defaults(func=_cmd_models_run)

    models_compare_parser = models_subparsers.add_parser(
        "compare", help="run the reproducible model-comparison task suite"
    )
    models_compare_parser.add_argument(
        "--models",
        nargs="*",
        default=None,
        help="model_ids to compare; omit for every registered model",
    )
    models_compare_parser.add_argument(
        "--tasks-config",
        default=str(DEFAULT_MODEL_COMPARISON_CONFIG),
        help="path to the comparison tasks YAML",
    )
    models_compare_parser.set_defaults(func=_cmd_models_compare)

    agent_parser = subparsers.add_parser(
        "agent", help="stateful multi-step agent reasoning & execution engine"
    )
    agent_subparsers = agent_parser.add_subparsers(dest="agent_command", required=True)

    agent_run_parser = agent_subparsers.add_parser("run", help="run one free-form agent task")
    agent_run_parser.add_argument("--goal", required=True, help="the task's goal")
    agent_run_parser.add_argument("--model-id", dest="model_id", required=True)
    _add_agent_task_args(agent_run_parser)
    agent_run_parser.set_defaults(func=_cmd_agent_run)

    agent_workflow_parser = agent_subparsers.add_parser(
        "run-workflow", help="run one of the three reference workflows"
    )
    agent_workflow_parser.add_argument(
        "workflow",
        choices=("docs-investigation", "github-issue", "multi-source-qa", "incident"),
    )
    agent_workflow_parser.add_argument(
        "--question", default=None, help="docs-investigation / multi-source-qa"
    )
    agent_workflow_parser.add_argument("--owner", default=None, help="github-issue: repo owner")
    agent_workflow_parser.add_argument("--repo", default=None, help="github-issue: repo name")
    agent_workflow_parser.add_argument(
        "--issue-number", dest="issue_number", type=int, default=None, help="github-issue"
    )
    agent_workflow_parser.add_argument("--symptom", default=None, help="incident")
    agent_workflow_parser.add_argument(
        "--scenario-id",
        dest="scenario_id",
        default=None,
        help="incident: set when investigating a deliberately injected scenarios.* fault",
    )
    agent_workflow_parser.add_argument("--model-id", dest="model_id", required=True)
    _add_agent_task_args(agent_workflow_parser)
    agent_workflow_parser.set_defaults(func=_cmd_agent_run_workflow)

    agent_status_parser = agent_subparsers.add_parser(
        "status", help="show a task's checkpointed state"
    )
    agent_status_parser.add_argument("task_id")
    agent_status_parser.set_defaults(func=_cmd_agent_status)

    agent_events_parser = agent_subparsers.add_parser(
        "events", help="list a task's structured execution events"
    )
    agent_events_parser.add_argument("task_id")
    agent_events_parser.set_defaults(func=_cmd_agent_events)

    agent_replay_parser = agent_subparsers.add_parser(
        "replay", help="reconstruct a task's timeline from its stored event log alone"
    )
    agent_replay_parser.add_argument("task_id")
    agent_replay_parser.set_defaults(func=_cmd_agent_replay)

    agent_resume_parser = agent_subparsers.add_parser("resume", help="resume a non-terminal task")
    agent_resume_parser.add_argument("task_id")
    agent_resume_parser.set_defaults(func=_cmd_agent_resume)

    agent_cancel_parser = agent_subparsers.add_parser(
        "cancel", help="cooperatively cancel a running task"
    )
    agent_cancel_parser.add_argument("task_id")
    agent_cancel_parser.set_defaults(func=_cmd_agent_cancel)

    agent_approve_parser = agent_subparsers.add_parser(
        "approve", help="approve the pending write action for an awaiting-approval task"
    )
    agent_approve_parser.add_argument("task_id")
    agent_approve_parser.set_defaults(func=_cmd_agent_approve)

    agent_reject_parser = agent_subparsers.add_parser(
        "reject", help="reject the pending write action for an awaiting-approval task"
    )
    agent_reject_parser.add_argument("task_id")
    agent_reject_parser.set_defaults(func=_cmd_agent_reject)

    memory_parser = subparsers.add_parser("memory", help="memory & context management subsystem")
    memory_subparsers = memory_parser.add_subparsers(dest="memory_command", required=True)

    memory_write_parser = memory_subparsers.add_parser("write", help="write one memory record")
    memory_write_parser.add_argument(
        "kind", choices=("working", "session", "episodic", "semantic", "procedural")
    )
    memory_write_parser.add_argument("--content", required=True, help="the record's text")
    memory_write_parser.add_argument("--task-id", dest="task_id", default=None)
    memory_write_parser.add_argument("--session-id", dest="session_id", default=None)
    memory_write_parser.add_argument("--tenant-id", dest="tenant_id", default=None)
    memory_write_parser.add_argument("--confidence", type=float, default=0.9)
    memory_write_parser.add_argument(
        "--source-refs", dest="source_refs", default=None, help="comma-separated"
    )
    memory_write_parser.add_argument("--goal", default=None, help="episodic/procedural")
    memory_write_parser.add_argument("--steps", default=None, help="procedural: comma-separated")
    memory_write_parser.add_argument("--status", default=None, help="episodic: task status")
    memory_write_parser.add_argument("--key", default=None, help="working: the scratch key")
    memory_write_parser.add_argument("--role", default=None, help="session: user/assistant")
    memory_write_parser.set_defaults(func=_cmd_memory_write)

    memory_query_parser = memory_subparsers.add_parser(
        "query", help="similarity query over semantic/procedural/episodic memory"
    )
    memory_query_parser.add_argument("kind", choices=("semantic", "procedural", "episodic"))
    memory_query_parser.add_argument("text", help="the query text")
    memory_query_parser.add_argument("--tenant-id", dest="tenant_id", default=None)
    memory_query_parser.add_argument("--k", type=int, default=10)
    memory_query_parser.set_defaults(func=_cmd_memory_query)

    memory_list_parser = memory_subparsers.add_parser(
        "list", help="plain filtered listing (no similarity ranking)"
    )
    memory_list_parser.add_argument(
        "--kind",
        choices=("working", "session", "episodic", "semantic", "procedural"),
        default=None,
    )
    memory_list_parser.add_argument("--task-id", dest="task_id", default=None)
    memory_list_parser.add_argument("--session-id", dest="session_id", default=None)
    memory_list_parser.add_argument("--tenant-id", dest="tenant_id", default=None)
    memory_list_parser.add_argument("--k", type=int, default=100)
    memory_list_parser.add_argument(
        "--include-expired", dest="include_expired", action="store_true"
    )
    memory_list_parser.set_defaults(func=_cmd_memory_list)

    memory_inspect_parser = memory_subparsers.add_parser(
        "inspect", help="show one memory record's full content"
    )
    memory_inspect_parser.add_argument("record_id")
    memory_inspect_parser.add_argument("--tenant-id", dest="tenant_id", default=None)
    memory_inspect_parser.set_defaults(func=_cmd_memory_inspect)

    memory_delete_parser = memory_subparsers.add_parser(
        "delete", help="delete one memory record (dry-run unless --yes)"
    )
    memory_delete_parser.add_argument("record_id")
    memory_delete_parser.add_argument("--tenant-id", dest="tenant_id", default=None)
    memory_delete_parser.add_argument(
        "--yes", action="store_true", help="actually delete, instead of a dry run"
    )
    memory_delete_parser.set_defaults(func=_cmd_memory_delete)

    memory_stats_parser = memory_subparsers.add_parser(
        "stats", help="record counts per memory kind"
    )
    memory_stats_parser.add_argument("--tenant-id", dest="tenant_id", default=None)
    memory_stats_parser.set_defaults(func=_cmd_memory_stats)

    otel_demo_parser = subparsers.add_parser(
        "otel-demo", help="stand up / tear down the pinned OTel Demo"
    )
    otel_demo_parser.add_argument("otel_demo_command", choices=("up", "down", "status"))
    otel_demo_parser.set_defaults(func=_cmd_otel_demo)

    scenarios_parser = subparsers.add_parser(
        "scenarios", help="fault-injection golden scenarios against the OTel Demo"
    )
    scenarios_subparsers = scenarios_parser.add_subparsers(dest="scenarios_command", required=True)

    scenarios_subparsers.add_parser("list", help="list the golden scenarios").set_defaults(
        func=_cmd_scenarios_list
    )

    scenarios_run_parser = scenarios_subparsers.add_parser(
        "run", help="inject -> investigate -> restore -> record, end to end"
    )
    scenarios_run_parser.add_argument("scenario_id")
    scenarios_run_parser.add_argument("--model-id", dest="model_id", required=True)
    scenarios_run_parser.set_defaults(func=_cmd_scenarios_run)

    scenarios_restore_parser = scenarios_subparsers.add_parser(
        "restore", help="manual escape hatch: restore a scenario's flag to its default"
    )
    scenarios_restore_parser.add_argument("scenario_id")
    scenarios_restore_parser.set_defaults(func=_cmd_scenarios_restore)

    evaluate_parser = subparsers.add_parser(
        "evaluate",
        help="score golden-scenario investigation runs for accuracy/cost/latency",
    )
    evaluate_subparsers = evaluate_parser.add_subparsers(dest="evaluate_command", required=True)
    evaluate_run_scenarios_parser = evaluate_subparsers.add_parser(
        "run-scenarios", help="run and score one or all golden scenarios end to end"
    )
    evaluate_run_scenarios_parser.add_argument(
        "--scenario-id", dest="scenario_id", default=None, help="omit to run every scenario"
    )
    evaluate_run_scenarios_parser.add_argument("--model-id", dest="model_id", required=True)
    evaluate_run_scenarios_parser.set_defaults(func=_cmd_evaluate_run_scenarios)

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
    if getattr(args, "command", None) == "agent" and args.agent_command == "run-workflow":
        if args.workflow == "github-issue" and (
            args.owner is None or args.repo is None or args.issue_number is None
        ):
            parser.error("run-workflow github-issue requires --owner, --repo, and --issue-number")
        if args.workflow in ("docs-investigation", "multi-source-qa") and args.question is None:
            parser.error(f"run-workflow {args.workflow} requires --question")
        if args.workflow == "incident" and args.symptom is None:
            parser.error("run-workflow incident requires --symptom")
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
