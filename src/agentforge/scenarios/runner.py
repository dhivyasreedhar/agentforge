"""`run_scenario` — inject → investigate → restore → record, with cleanup
guaranteed via `finally` so a mid-investigation crash never leaves a fault live.
Telemetry snapshotting and the investigation itself are injected as callables
(`snapshot_fn`, `investigate_fn`) rather than imported directly — this package
stays a thin orchestrator over `core.models`/`scenarios.models` only; the actual
tool-calling composition (which needs the real `ToolExecutor`/`AgentOrchestrator`)
lives in `cli.py`, the project's existing composition-root exception.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from agentforge.core.models import GoldenScenario
from agentforge.scenarios.fault_injector import FaultInjector
from agentforge.scenarios.models import FaultInjectionRecord

SnapshotFn = Callable[[GoldenScenario], Awaitable[dict[str, Any]]]
InvestigateFn = Callable[[GoldenScenario], Awaitable[Any]]


def append_experiment_record(path: Path, record: FaultInjectionRecord) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(record.model_dump_json() + "\n")


async def run_scenario(
    scenario: GoldenScenario,
    *,
    injector: FaultInjector,
    snapshot_fn: SnapshotFn,
    investigate_fn: InvestigateFn,
    experiment_log_path: Path,
) -> tuple[FaultInjectionRecord, Any]:
    baseline = await snapshot_fn(scenario)
    record = await injector.activate(scenario)
    record = record.model_copy(update={"baseline_telemetry": baseline})
    try:
        observed = await snapshot_fn(scenario)
        record = record.model_copy(update={"observed_telemetry": observed})
        investigation_result = await investigate_fn(scenario)
    finally:
        record = await injector.restore(scenario, record)
        append_experiment_record(experiment_log_path, record)
    return record, investigation_result
