"""Phase 11 experiment runner — the real research-contribution sweep described in
`docs/RESEARCH_PLAN.md`: {5 fixed/adaptive policies} x {5 golden scenarios} x
`--repetitions` runs for the main comparison, plus the 4 ablation variants of
`HeuristicAdaptivePolicy` (one decision disabled at a time) on the held-out test
split only (`scenarios.dev_test_split.TEST_SCENARIO_IDS`).

**Real-cost warning**: the primary investigation call itself now runs on
`claude-haiku-5-5` (not the local `llama3.2:3b` tier) — switched after
`docs/RESEARCH_RESULTS.md`'s small preliminary run found `llama3.2:3b` failed the
planner's very first step on 10/10 runs, a real, billed-cost-wasting bug, not a
tuning choice. On top of that, once a run's `BudgetController` resolves a step to
the `mid` or `capable` model tier (`configs/models/registry.yaml`'s `tiers:`
section — currently `claude-haiku-5-5`/`claude-opus-5-5`), that step makes a
further real, billed Anthropic API call. `FixedExpensivePolicy` and
`HeuristicAdaptivePolicy` (whenever it escalates) do this routinely. By default
this script only prints the planned run count and a rough cost estimate
(`--dry-run`, the default) — it makes no real calls unless `--execute` is passed
explicitly, after you've reviewed that estimate.

Learned-policy training-data note: `LearnedRoutingPolicy.allocate`'s training
examples are collected by *actually running* the three dev-split scenarios once each
under `HeuristicAdaptivePolicy`, wrapped in `_FeatureRecordingPolicy` below, which
snapshots `evaluation.features.compute_features`'s real live feature vector at the
exact moment `allocate` is called during that real run — not a retrospective
reconstruction. Each snapshot is paired with that step's real eventual outcome
(`"done"` -> success, anything else -> failure) once the run finishes. Given only 3
dev scenarios, this is very likely still below `LearnedRoutingPolicy.
MIN_TRAINING_EXAMPLES` — expected and reported as such, not routed around.

Every run's metrics are written as one JSON line to
`experiments/<run_id>/raw_results.jsonl` and also inserted into Phase 10's
`evaluation_runs` Postgres table (when `settings.database_url` is configured), tagged
with `policy_name`/`repetition`/`ablation_flags`, so `scripts/
analyze_research_experiments.py` and later regression queries both work.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from agentforge.agents import sdk as agent_sdk
from agentforge.agents.workflows import build_incident_investigation_task
from agentforge.core.config import Settings, get_settings
from agentforge.core.errors import AgentForgeError
from agentforge.core.models import (
    AgentState,
    AgentTask,
    GoldenScenario,
    MetricResult,
    PlanStep,
    ScoringContext,
)
from agentforge.core.protocols import BudgetController
from agentforge.evaluation.features import StepFeatures, compute_features
from agentforge.evaluation.metrics import extract_incident_report, score_run
from agentforge.evaluation.policies.fixed import (
    FixedCheapPolicy,
    FixedEvenSplitPolicy,
    FixedExpensivePolicy,
)
from agentforge.evaluation.policies.heuristic import HeuristicAdaptivePolicy
from agentforge.evaluation.policies.learned import LearnedRoutingPolicy
from agentforge.evaluation.regression_store import PostgresEvaluationStore
from agentforge.integrations.otel_demo.log_query import build_query_logs_tool
from agentforge.integrations.otel_demo.metric_query import build_query_metrics_tool
from agentforge.integrations.otel_demo.trace_query import build_search_traces_tool
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.scenarios.definitions import ALL_SCENARIOS, SCENARIOS_BY_ID
from agentforge.scenarios.dev_test_split import DEV_SCENARIO_IDS, TEST_SCENARIO_IDS
from agentforge.scenarios.fault_injector import FaultInjector
from agentforge.scenarios.runner import run_scenario

REPETITIONS_DEFAULT = 3
_MID_OR_CAPABLE_TIERS = {"mid", "capable"}


class _FeatureRecordingPolicy:
    """Wraps a real `BudgetController`, additionally recording the live feature
    vector `compute_features` produced at the moment `allocate` was actually called
    — used only to build `LearnedRoutingPolicy` training examples, never a real
    policy on its own.
    """

    def __init__(self, inner: BudgetController) -> None:
        self._inner = inner
        self.recorded: dict[str, StepFeatures] = {}

    async def allocate(self, task: AgentTask, state: AgentState, step: PlanStep) -> Any:
        self.recorded[step.step_id] = compute_features(state, step)
        return await self._inner.allocate(task, state, step)

    async def record_spend(self, *args: Any, **kwargs: Any) -> None:
        await self._inner.record_spend(*args, **kwargs)

    async def should_verify(self, task: AgentTask, state: AgentState) -> bool:
        return await self._inner.should_verify(task, state)

    async def should_stop(self, task: AgentTask, state: AgentState) -> tuple[bool, str]:
        return await self._inner.should_stop(task, state)


@dataclass
class PlannedRun:
    scenario_id: str
    policy_name: str
    repetition: int
    ablation_flags: dict[str, bool]
    uses_hosted_tier: bool


def _fixed_policy_uses_hosted_tier(policy_name: str) -> bool:
    return policy_name in ("fixed-expensive", "fixed-even", "heuristic", "learned")


def plan_runs(*, repetitions: int, ablation_scenario_ids: list[str]) -> list[PlannedRun]:
    policies = ["fixed-cheap", "fixed-expensive", "fixed-even", "heuristic", "learned"]
    runs: list[PlannedRun] = []
    for scenario in ALL_SCENARIOS:
        for policy_name in policies:
            for repetition in range(repetitions):
                runs.append(
                    PlannedRun(
                        scenario_id=scenario.scenario_id,
                        policy_name=policy_name,
                        repetition=repetition,
                        ablation_flags={},
                        uses_hosted_tier=_fixed_policy_uses_hosted_tier(policy_name),
                    )
                )

    ablation_axes = [
        "adaptive_model_routing",
        "adaptive_retrieval",
        "adaptive_verification",
        "early_stopping",
    ]
    for scenario_id in ablation_scenario_ids:
        for axis in ablation_axes:
            flags = {a: (a != axis) for a in ablation_axes}
            for repetition in range(repetitions):
                runs.append(
                    PlannedRun(
                        scenario_id=scenario_id,
                        policy_name="heuristic-ablation",
                        repetition=repetition,
                        ablation_flags=flags,
                        uses_hosted_tier=True,
                    )
                )
    return runs


def _build_policy(
    policy_name: str,
    registry: ModelCapabilityRegistry,
    *,
    ablation_flags: dict[str, bool] | None = None,
    learned_training_examples: list[tuple[StepFeatures, bool]] | None = None,
) -> BudgetController:
    if policy_name == "fixed-cheap":
        return FixedCheapPolicy(registry)
    if policy_name == "fixed-expensive":
        return FixedExpensivePolicy(registry)
    if policy_name == "fixed-even":
        return FixedEvenSplitPolicy(registry)
    if policy_name == "heuristic":
        return HeuristicAdaptivePolicy(registry)
    if policy_name == "heuristic-ablation":
        flags = ablation_flags or {}
        return HeuristicAdaptivePolicy(
            registry,
            adaptive_model_routing=flags.get("adaptive_model_routing", True),
            adaptive_retrieval=flags.get("adaptive_retrieval", True),
            adaptive_verification=flags.get("adaptive_verification", True),
            early_stopping=flags.get("early_stopping", True),
        )
    if policy_name == "learned":
        return LearnedRoutingPolicy(registry, training_examples=learned_training_examples or [])
    raise ValueError(f"unknown policy_name {policy_name!r}")


def _make_investigate(
    recorder: BudgetController,
) -> Callable[[GoldenScenario], Awaitable[dict[str, Any]]]:
    async def investigate(s: GoldenScenario) -> dict[str, Any]:
        task = build_incident_investigation_task(
            s.symptom, model_id="claude-haiku-5-5", scenario_id=s.scenario_id
        )
        await agent_sdk.run_agent_task(task, scenario_id=s.scenario_id, budget_controller=recorder)
        return {"task_id": task.task_id}

    return investigate


async def _collect_learned_training_examples(
    *,
    registry: ModelCapabilityRegistry,
    injector: FaultInjector,
    snapshot_fn: Callable[[GoldenScenario], Awaitable[dict[str, Any]]],
    experiment_log_path: Path,
) -> list[tuple[StepFeatures, bool]]:
    examples: list[tuple[StepFeatures, bool]] = []
    for scenario_id in DEV_SCENARIO_IDS:
        scenario = SCENARIOS_BY_ID[scenario_id]
        recorder = _FeatureRecordingPolicy(HeuristicAdaptivePolicy(registry))

        try:
            _record, investigation = await run_scenario(
                scenario,
                injector=injector,
                snapshot_fn=snapshot_fn,
                investigate_fn=_make_investigate(recorder),
                experiment_log_path=experiment_log_path,
            )
        except (AgentForgeError, TimeoutError):
            continue

        state = await agent_sdk.get_task_status(investigation["task_id"])
        if state is None:
            continue
        final_status_by_step = {s.step_id: s.status for s in state.plan.steps}
        for step_id, features in recorder.recorded.items():
            status = final_status_by_step.get(step_id)
            if status not in ("done", "failed"):
                continue
            examples.append((features, status == "done"))
    return examples


@dataclass
class RunOutcome:
    scenario_id: str
    policy_name: str
    repetition: int
    ablation_flags: dict[str, bool]
    status: str
    task_id: str | None
    metrics: list[MetricResult]
    error: str | None = None

    def as_json_record(self) -> dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "policy_name": self.policy_name,
            "repetition": self.repetition,
            "ablation_flags": self.ablation_flags,
            "status": self.status,
            "task_id": self.task_id,
            "error": self.error,
            "metrics": [m.model_dump(mode="json") for m in self.metrics],
        }


async def _run_one(
    *,
    planned: PlannedRun,
    registry: ModelCapabilityRegistry,
    injector: FaultInjector,
    snapshot_fn: Callable[[GoldenScenario], Awaitable[dict[str, Any]]],
    experiment_log_path: Path,
    learned_training_examples: list[tuple[StepFeatures, bool]],
) -> RunOutcome:
    scenario = SCENARIOS_BY_ID[planned.scenario_id]
    policy = _build_policy(
        planned.policy_name,
        registry,
        ablation_flags=planned.ablation_flags,
        learned_training_examples=learned_training_examples,
    )

    async def investigate(s: GoldenScenario) -> dict[str, Any]:
        task = build_incident_investigation_task(
            s.symptom, model_id="claude-haiku-5-5", scenario_id=s.scenario_id
        )
        result = await agent_sdk.run_agent_task(
            task, scenario_id=s.scenario_id, budget_controller=policy
        )
        return {"task_id": task.task_id, "result": result}

    try:
        _record, investigation = await run_scenario(
            scenario,
            injector=injector,
            snapshot_fn=snapshot_fn,
            investigate_fn=investigate,
            experiment_log_path=experiment_log_path,
        )
    except (AgentForgeError, TimeoutError) as exc:
        return RunOutcome(
            scenario_id=planned.scenario_id,
            policy_name=planned.policy_name,
            repetition=planned.repetition,
            ablation_flags=planned.ablation_flags,
            status="error",
            task_id=None,
            metrics=[],
            error=str(exc),
        )

    task_id = investigation["task_id"]
    result = investigation["result"]
    state = await agent_sdk.get_task_status(task_id)
    events = await agent_sdk.get_task_events(task_id)
    report = extract_incident_report(state) if state is not None else None
    context = ScoringContext(result=result, events=events, report=report)
    metrics = score_run(context, scenario)
    return RunOutcome(
        scenario_id=planned.scenario_id,
        policy_name=planned.policy_name,
        repetition=planned.repetition,
        ablation_flags=planned.ablation_flags,
        status=result.status,
        task_id=task_id,
        metrics=metrics,
    )


async def _main(args: argparse.Namespace) -> None:
    settings: Settings = get_settings()
    registry = ModelCapabilityRegistry.from_yaml(agent_sdk.DEFAULT_MODEL_REGISTRY_CONFIG)
    planned_runs = plan_runs(repetitions=args.repetitions, ablation_scenario_ids=TEST_SCENARIO_IDS)
    hosted_call_runs = sum(1 for p in planned_runs if p.uses_hosted_tier)

    print(f"Planned runs: {len(planned_runs)} total, {hosted_call_runs} use a hosted model tier.")
    print("By policy:")
    counts: dict[str, int] = {}
    for p in planned_runs:
        counts[p.policy_name] = counts.get(p.policy_name, 0) + 1
    for policy_name, count in sorted(counts.items()):
        print(f"  {policy_name}: {count}")

    if not args.execute:
        print(
            "\nDry run only (default) -- no real API calls were made. "
            "Re-run with --execute after confirming this plan's cost/time is acceptable."
        )
        return

    run_id = args.run_id or datetime.now().strftime("%Y%m%d-%H%M%S")
    output_dir = Path("experiments") / run_id
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_results_path = output_dir / "raw_results.jsonl"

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
    experiment_log_path = settings.data_dir / "incidents" / "experiments.jsonl"

    async def snapshot(scenario: GoldenScenario) -> dict[str, Any]:
        service = scenario.expected_service
        metrics_out = await metrics_handler(
            {"promql": f'sum(rate(calls_total{{service_name="{service}"}}[5m]))'}
        )
        traces = await traces_handler({"service": service, "limit": 5})
        logs = await logs_handler({"service": service, "max_results": 5})
        return {"metrics": metrics_out, "traces": traces, "logs": logs}

    eval_store: PostgresEvaluationStore | None = None
    if settings.database_url is not None:
        eval_store = PostgresEvaluationStore(str(settings.database_url))
        await eval_store.connect()

    try:
        print("\nCollecting LearnedRoutingPolicy training examples from the dev split...")
        learned_training_examples = await _collect_learned_training_examples(
            registry=registry,
            injector=injector,
            snapshot_fn=snapshot,
            experiment_log_path=experiment_log_path,
        )
        print(
            f"Collected {len(learned_training_examples)} training examples "
            f"(LearnedRoutingPolicy.MIN_TRAINING_EXAMPLES = "
            f"{LearnedRoutingPolicy.MIN_TRAINING_EXAMPLES})."
        )

        with raw_results_path.open("a", encoding="utf-8") as handle:
            for i, planned in enumerate(planned_runs, start=1):
                print(
                    f"[{i}/{len(planned_runs)}] {planned.policy_name} / "
                    f"{planned.scenario_id} / rep {planned.repetition}"
                )
                outcome = await _run_one(
                    planned=planned,
                    registry=registry,
                    injector=injector,
                    snapshot_fn=snapshot,
                    experiment_log_path=experiment_log_path,
                    learned_training_examples=learned_training_examples,
                )
                handle.write(json.dumps(outcome.as_json_record()) + "\n")
                handle.flush()
                if eval_store is not None and outcome.task_id is not None:
                    await eval_store.record(
                        run_id=str(uuid4()),
                        task_id=outcome.task_id,
                        scenario_id=outcome.scenario_id,
                        metrics=outcome.metrics,
                        policy_name=outcome.policy_name,
                        repetition=outcome.repetition,
                        ablation_flags=outcome.ablation_flags,
                    )
    finally:
        for client in (jaeger, prometheus, opensearch, ofrep):
            await client.aclose()
        if eval_store is not None:
            await eval_store.aclose()

    print(f"\nDone. Raw results written to {raw_results_path}")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repetitions", type=int, default=REPETITIONS_DEFAULT)
    parser.add_argument(
        "--execute",
        action="store_true",
        help="actually make real (billed, for hosted tiers) API calls; default is a dry "
        "run that only prints the planned run count",
    )
    parser.add_argument("--run-id", default=None, help="defaults to a timestamp")
    return parser


if __name__ == "__main__":
    asyncio.run(_main(build_arg_parser().parse_args()))
