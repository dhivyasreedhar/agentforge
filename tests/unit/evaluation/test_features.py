from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

from agentforge.core.models import (
    AgentState,
    Budget,
    EvidenceReference,
    ExecutionPlan,
    PlanStep,
    StepDependency,
)
from agentforge.evaluation.features import compute_features

_NOW = datetime.now(UTC)


def _budget(**overrides: object) -> Budget:
    defaults: dict[str, object] = {
        "total_tokens": 1000,
        "total_usd": Decimal("1.00"),
        "total_seconds": 100.0,
        "max_steps": 10,
    }
    defaults.update(overrides)
    return Budget(**defaults)  # type: ignore[arg-type]


def _plan(steps: list[PlanStep], dependencies: list[StepDependency] | None = None) -> ExecutionPlan:
    return ExecutionPlan(
        plan_id="p1", goal="investigate", steps=steps, dependencies=dependencies or []
    )


def _state(plan: ExecutionPlan, **overrides: object) -> AgentState:
    defaults: dict[str, object] = {
        "task_id": "t1",
        "status": "running",
        "plan": plan,
        "budget": _budget(),
        "strategy": "plan_and_execute",
        "model_id": "fake-model",
        "created_at": _NOW,
        "updated_at": _NOW,
    }
    defaults.update(overrides)
    return AgentState(**defaults)  # type: ignore[arg-type]


def test_plan_length_and_tool_dependency_count() -> None:
    step_a = PlanStep(step_id="a", description="a", kind="tool_call", tool_name="t")
    step_b = PlanStep(step_id="b", description="b", kind="tool_call", tool_name="t")
    plan = _plan([step_a, step_b], [StepDependency(step_id="b", depends_on_step_id="a")])
    state = _state(plan)

    features_a = compute_features(state, step_a)
    features_b = compute_features(state, step_b)

    assert features_a.plan_length == 2
    assert features_a.tool_dependency_count == 0
    assert features_b.tool_dependency_count == 1


def test_evidence_coverage_and_prior_tool_failures() -> None:
    step_a = PlanStep(
        step_id="a", description="a", kind="tool_call", tool_name="t", status="failed"
    )
    step_b = PlanStep(step_id="b", description="b", kind="tool_call", tool_name="t")
    plan = _plan([step_a, step_b])
    evidence = [
        EvidenceReference(
            evidence_id="e1",
            source_step_id="a",
            source_kind="tool_result",
            content="{}",
            citation="tool:t",
        )
    ]
    state = _state(plan, evidence=evidence)

    features = compute_features(state, step_b)

    assert features.evidence_coverage == 0.5
    assert features.prior_tool_failures == 1


def test_remaining_budget_fractions() -> None:
    step = PlanStep(step_id="a", description="a", kind="tool_call", tool_name="t")
    plan = _plan([step])
    budget = _budget(spent_tokens=500, spent_usd=Decimal("0.25"), spent_seconds=25.0, spent_steps=3)
    state = _state(plan, budget=budget)

    features = compute_features(state, step)

    assert features.remaining_tokens_fraction == 0.5
    assert features.remaining_usd_fraction == 0.75
    assert features.remaining_seconds_fraction == 0.75
    assert features.remaining_steps_fraction == 0.7


def test_retrieval_score_spread_is_none_without_retrieval_evidence() -> None:
    step = PlanStep(step_id="a", description="a", kind="tool_call", tool_name="t")
    plan = _plan([step])
    state = _state(plan)

    features = compute_features(state, step)

    assert features.retrieval_score_spread is None


def test_retrieval_score_spread_reads_most_recent_knowledge_retrieval_evidence() -> None:
    step = PlanStep(step_id="a", description="a", kind="tool_call", tool_name="t")
    plan = _plan([step])
    stale_payload = json.dumps(
        {"results": [{"dense_score": 0.5, "sparse_score": 0.5}, {"dense_score": 0.1}]}
    )
    fresh_payload = json.dumps(
        {"results": [{"dense_score": 0.9, "sparse_score": 0.85}, {"dense_score": 0.2}]}
    )
    evidence = [
        EvidenceReference(
            evidence_id="e1",
            source_step_id="a",
            source_kind="tool_result",
            content=stale_payload,
            citation="tool:knowledge_retrieval",
        ),
        EvidenceReference(
            evidence_id="e2",
            source_step_id="a",
            source_kind="tool_result",
            content=fresh_payload,
            citation="tool:knowledge_retrieval",
        ),
    ]
    state = _state(plan, evidence=evidence)

    features = compute_features(state, step)

    assert features.retrieval_score_spread == 0.7


def test_retrieval_score_spread_ignores_malformed_json() -> None:
    step = PlanStep(step_id="a", description="a", kind="tool_call", tool_name="t")
    plan = _plan([step])
    evidence = [
        EvidenceReference(
            evidence_id="e1",
            source_step_id="a",
            source_kind="tool_result",
            content="not json",
            citation="tool:knowledge_retrieval",
        )
    ]
    state = _state(plan, evidence=evidence)

    features = compute_features(state, step)

    assert features.retrieval_score_spread is None
