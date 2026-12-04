"""Deterministic DAG scheduling over `ExecutionPlan.dependencies` — independently
implemented, not imported, from `tools/executor.py`'s `_topological_levels` pattern
(the same algorithm, since it's the correct one for this shape of problem), because
`agents` must depend only on `core`, never on `tools`'s concrete module.
"""

from __future__ import annotations

from agentforge.core.errors import PlanningError
from agentforge.core.models import ExecutionPlan


def _dependency_map(plan: ExecutionPlan) -> dict[str, set[str]]:
    step_ids = {step.step_id for step in plan.steps}
    depends_on: dict[str, set[str]] = {step_id: set() for step_id in step_ids}
    for dep in plan.dependencies:
        if dep.step_id not in step_ids:
            raise PlanningError(f"dependency references unknown step_id {dep.step_id!r}")
        if dep.depends_on_step_id not in step_ids:
            raise PlanningError(f"dependency references unknown step_id {dep.depends_on_step_id!r}")
        depends_on[dep.step_id].add(dep.depends_on_step_id)
    return depends_on


def validate_plan(plan: ExecutionPlan) -> None:
    """Raises `PlanningError` if `plan` references an unknown step_id in any
    dependency, or if its dependencies form a cycle. Called right after a `Planner`
    produces or revises a plan — a structurally invalid plan is never scheduled.
    """

    topological_levels(plan)


def topological_levels(plan: ExecutionPlan) -> list[list[str]]:
    """Groups every step_id into levels where each level's steps have all their
    dependencies satisfied by a strictly earlier level — the levels run in sequence,
    the step_ids within one level are independent and may run concurrently. Raises
    `PlanningError` on a cycle (or an unknown step_id reference).
    """

    remaining = {step_id: set(deps) for step_id, deps in _dependency_map(plan).items()}
    levels: list[list[str]] = []
    while remaining:
        ready = sorted(step_id for step_id, deps in remaining.items() if not deps)
        if not ready:
            raise PlanningError(f"cyclic step dependency detected among: {sorted(remaining)}")
        levels.append(ready)
        for step_id in ready:
            del remaining[step_id]
        for deps in remaining.values():
            deps.difference_update(ready)
    return levels


def ready_steps(plan: ExecutionPlan, completed_step_ids: set[str]) -> list[str]:
    """The step_ids that are not already `done`/`failed`/`skipped` and whose
    dependencies are all in `completed_step_ids` — the orchestrator's incremental
    "what can run right now" query, so resuming a partially-completed plan naturally
    skips already-finished steps without recomputing the whole schedule.
    """

    depends_on = _dependency_map(plan)
    step_by_id = {step.step_id: step for step in plan.steps}
    ready = [
        step_id
        for step_id, step in step_by_id.items()
        if step.status not in ("done", "failed", "skipped")
        and depends_on.get(step_id, set()) <= completed_step_ids
    ]
    return sorted(ready)


def sink_step_ids(plan: ExecutionPlan) -> set[str]:
    """Step ids nothing else depends on — a plan's terminal step(s), per the
    planner's own system prompt always exactly one final step that produces the
    answer to the goal (a synthesis `model_call`, or a `tool_call` naming a
    report-generation tool the goal specifically asked for). Used so early
    stopping can still run this step instead of skipping it outright — stopping
    evidence-gathering early is not the same as abandoning the plan's actual
    deliverable.
    """

    depended_on = {dep.depends_on_step_id for dep in plan.dependencies}
    return {step.step_id for step in plan.steps} - depended_on
