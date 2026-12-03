"""A composition-root exception (see `docs/ARCHITECTURE.md` Section 3, alongside
`agents.sdk` and `cli.py`): the real Jaeger/Prometheus/OpenSearch/OFREP `httpx`
clients + `FaultInjector` + `agents.sdk` wiring that `scenarios.runner.run_scenario`'s
own injected `snapshot_fn`/`investigate_fn` callables need a real caller to build.

`scenarios.runner`'s own docstring deliberately keeps that module a thin orchestrator
over `core.models`/`scenarios.models` only, leaving "the actual tool-calling
composition" to a composition root. Before Phase 12 there was exactly one such
caller (`cli.py`'s `_cmd_scenarios_run`/`_cmd_evaluate_run_scenarios`, with the wiring
inlined); the new `/v1/benchmarks` API route needs the identical composition, so this
module factors it out into one shared implementation both callers use — never two
copies of the same ~30 lines of client/injector wiring drifting apart.
"""

from __future__ import annotations

import httpx

from agentforge.agents import sdk as agent_sdk
from agentforge.agents.orchestrator import AgentOrchestrator
from agentforge.agents.workflows import build_incident_investigation_task
from agentforge.core.config import Settings
from agentforge.core.models import ExecutionResult, GoldenScenario, MetricResult, ScoringContext
from agentforge.core.protocols import BudgetController
from agentforge.evaluation.metrics import extract_incident_report, score_run
from agentforge.evaluation.regression_store import PostgresEvaluationStore
from agentforge.integrations.otel_demo.log_query import build_query_logs_tool
from agentforge.integrations.otel_demo.metric_query import build_query_metrics_tool
from agentforge.integrations.otel_demo.trace_query import build_search_traces_tool
from agentforge.scenarios.definitions import SCENARIOS_BY_ID
from agentforge.scenarios.fault_injector import FaultInjector
from agentforge.scenarios.models import FaultInjectionRecord
from agentforge.scenarios.runner import run_scenario


async def run_golden_scenario(
    scenario_id: str,
    *,
    settings: Settings,
    model_id: str = "llama3.2:3b",
    budget_controller: BudgetController | None = None,
) -> tuple[FaultInjectionRecord, str, ExecutionResult]:
    """Injects `scenario_id`'s fault, snapshots real telemetry, runs a real
    `build_incident_investigation_task` investigation against it, restores the
    fault (always, even on failure — `run_scenario`'s own `finally`), and returns
    the fault-injection record, the investigation's `task_id`, and its
    `ExecutionResult`. Raises whatever `run_scenario`/the investigation itself
    raises — callers that want the Phase 10 batch's "one scenario's failure
    doesn't lose the others" behavior catch `(AgentForgeError, TimeoutError)`
    themselves, same as `cli.py` already does.
    """

    scenario = SCENARIOS_BY_ID[scenario_id]
    jaeger = httpx.AsyncClient(base_url=str(settings.otel_demo_jaeger_url), timeout=15.0)
    prometheus = httpx.AsyncClient(base_url=str(settings.otel_demo_prometheus_url), timeout=15.0)
    opensearch = httpx.AsyncClient(base_url=str(settings.otel_demo_opensearch_url), timeout=15.0)
    ofrep = httpx.AsyncClient(base_url=str(settings.otel_demo_flagd_ofrep_url), timeout=15.0)
    _, metrics_handler = build_query_metrics_tool(prometheus)
    _, traces_handler = build_search_traces_tool(jaeger)
    _, logs_handler = build_query_logs_tool(opensearch)
    injector = FaultInjector(
        flagd_config_path=settings.otel_demo_flagd_config_path, ofrep_client=ofrep
    )

    async def snapshot(_scenario: GoldenScenario) -> dict[str, object]:
        service = scenario.expected_service
        metrics_out = await metrics_handler(
            {"promql": f'sum(rate(calls_total{{service_name="{service}"}}[5m]))'}
        )
        traces = await traces_handler({"service": service, "limit": 5})
        logs = await logs_handler({"service": service, "max_results": 5})
        return {"metrics": metrics_out, "traces": traces, "logs": logs}

    async def investigate(_scenario: GoldenScenario) -> tuple[str, ExecutionResult]:
        task = build_incident_investigation_task(
            scenario.symptom, model_id=model_id, scenario_id=scenario.scenario_id
        )
        result = await agent_sdk.run_agent_task(
            task, scenario_id=scenario.scenario_id, budget_controller=budget_controller
        )
        return task.task_id, result

    try:
        record, (task_id, result) = await run_scenario(
            scenario,
            injector=injector,
            snapshot_fn=snapshot,
            investigate_fn=investigate,
            experiment_log_path=settings.data_dir / "incidents" / "experiments.jsonl",
        )
    finally:
        for client in (jaeger, prometheus, opensearch, ofrep):
            await client.aclose()
    return record, task_id, result


async def score_scenario_run(
    task_id: str,
    scenario_id: str,
    *,
    eval_store: PostgresEvaluationStore | None = None,
) -> list[MetricResult]:
    """Scores an already-finished investigation (Phase 10): reads the real
    `AgentState`/`ExecutionEvent`s back from the checkpoint store, extracts the
    `IncidentReport` if one was produced, and runs the real
    `AffectedServiceMatch`/`RootCauseKeywordMatch`/`Cost`/`Latency` metrics.
    Records into `evaluation_runs` when `eval_store` is given — the caller decides
    whether Postgres is configured, same optional-infra posture as everywhere else.
    """

    scenario = SCENARIOS_BY_ID[scenario_id]
    state = await agent_sdk.get_task_status(task_id)
    if state is None:
        return []
    events = await agent_sdk.get_task_events(task_id)
    report = extract_incident_report(state)
    execution_result = AgentOrchestrator.build_result(state)
    context = ScoringContext(result=execution_result, events=events, report=report)
    metrics = score_run(context, scenario)

    if eval_store is not None:
        await eval_store.record(
            run_id=task_id, task_id=task_id, scenario_id=scenario.scenario_id, metrics=metrics
        )
    return metrics
