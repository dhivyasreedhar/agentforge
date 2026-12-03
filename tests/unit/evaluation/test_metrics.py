from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from agentforge.core.models import (
    AgentState,
    Budget,
    ExecutionEvent,
    ExecutionPlan,
    ExecutionResult,
    GoldenScenario,
    IncidentReport,
    PlanStep,
    ScoringContext,
)
from agentforge.evaluation.metrics import (
    AffectedServiceMatch,
    Cost,
    Latency,
    RootCauseKeywordMatch,
    extract_incident_report,
    score_run,
)

_SCENARIO = GoldenScenario(
    scenario_id="s1",
    category="failed_requests",
    injected_fault="cartFailure",
    expected_service="cart",
    root_cause_keywords=["cartFailure", "cart", "checkout"],
    symptom="cart is broken",
    expected_root_cause="cartFailure flag causes cart to fail",
)


def _budget(spent_usd: str = "0.10") -> Budget:
    return Budget(
        total_tokens=1000,
        total_usd=Decimal("1.00"),
        total_seconds=60.0,
        max_steps=5,
        spent_usd=Decimal(spent_usd),
    )


def _result() -> ExecutionResult:
    return ExecutionResult(task_id="t1", status="done", summary="done", budget_spent=_budget())


def _report(
    *, affected_services: list[str], observations: list[str], remediation: str = ""
) -> IncidentReport:
    return IncidentReport(
        symptoms=["cart is broken"],
        affected_services=affected_services,
        observations=observations,
        confidence=0.9,
        recommended_remediation=remediation,
        generated_at=datetime.now(UTC),
    )


def _events(n: int, spacing_seconds: float = 1.0) -> list[ExecutionEvent]:
    base = datetime.now(UTC)
    return [
        ExecutionEvent(
            event_id=f"e{i}",
            task_id="t1",
            event_type="step_started",
            occurred_at=base + timedelta(seconds=i * spacing_seconds),
            summary=f"step {i}",
        )
        for i in range(n)
    ]


def test_affected_service_match_scores_1_when_expected_service_present() -> None:
    context = ScoringContext(
        result=_result(), report=_report(affected_services=["cart", "checkout"], observations=[])
    )
    result = AffectedServiceMatch().score(context, _SCENARIO)
    assert result.value == 1.0
    assert result.passed is True


def test_affected_service_match_scores_0_when_expected_service_absent() -> None:
    context = ScoringContext(
        result=_result(), report=_report(affected_services=["payment"], observations=[])
    )
    result = AffectedServiceMatch().score(context, _SCENARIO)
    assert result.value == 0.0
    assert result.passed is False


def test_affected_service_match_scores_0_when_no_report() -> None:
    context = ScoringContext(result=_result(), report=None)
    result = AffectedServiceMatch().score(context, _SCENARIO)
    assert result.value == 0.0
    assert result.passed is False


def test_root_cause_keyword_match_gives_partial_credit() -> None:
    context = ScoringContext(
        result=_result(),
        report=_report(
            affected_services=["cart"], observations=["the cart service is failing requests"]
        ),
    )
    result = RootCauseKeywordMatch().score(context, _SCENARIO)
    # "cart" matches in "cart service"; "cartFailure" and "checkout" do not.
    assert result.value == 1 / 3
    assert result.passed is False


def test_root_cause_keyword_match_full_credit_when_all_keywords_present() -> None:
    context = ScoringContext(
        result=_result(),
        report=_report(
            affected_services=["cart"],
            observations=["cartFailure flag found"],
            remediation="disable cartFailure and let checkout at cart proceed",
        ),
    )
    result = RootCauseKeywordMatch().score(context, _SCENARIO)
    assert result.value == 1.0
    assert result.passed is True


def test_cost_reads_spent_usd_from_budget() -> None:
    context = ScoringContext(result=_result(), report=None)
    result = Cost().score(context, _SCENARIO)
    assert result.value == 0.10


def test_latency_is_zero_with_fewer_than_two_events() -> None:
    context = ScoringContext(result=_result(), events=_events(1), report=None)
    assert Latency().score(context, _SCENARIO).value == 0.0


def test_latency_is_first_to_last_event_span() -> None:
    context = ScoringContext(result=_result(), events=_events(3, spacing_seconds=2.0), report=None)
    assert Latency().score(context, _SCENARIO).value == 4.0


def test_score_run_returns_all_four_metrics() -> None:
    context = ScoringContext(result=_result(), events=_events(2), report=None)
    results = score_run(context, _SCENARIO)
    assert {m.metric_name for m in results} == {
        "affected_service_match",
        "root_cause_keyword_match",
        "cost_usd",
        "latency_seconds",
    }


def _state_with_report_step(*, status: str, output: dict[str, object] | None) -> AgentState:
    step = PlanStep(
        step_id="report-step",
        description="generate the report",
        kind="tool_call",
        tool_name="generate_incident_report",
        status=status,  # type: ignore[arg-type]
    )
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[step])
    return AgentState(
        task_id="t1",
        status="done",
        plan=plan,
        budget=_budget(),
        strategy="planner_executor_verifier",
        model_id="fake-model",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
        step_results={"report-step": output} if output is not None else {},
    )


def test_extract_incident_report_finds_and_validates_the_report_step() -> None:
    report = _report(affected_services=["cart"], observations=["obs"])
    state = _state_with_report_step(status="done", output=report.model_dump(mode="json"))
    extracted = extract_incident_report(state)
    assert extracted is not None
    assert extracted.affected_services == ["cart"]


def test_extract_incident_report_is_none_when_step_did_not_succeed() -> None:
    state = _state_with_report_step(status="failed", output=None)
    assert extract_incident_report(state) is None


def test_extract_incident_report_is_none_when_no_such_step_in_plan() -> None:
    plan = ExecutionPlan(plan_id="p1", goal="investigate", steps=[])
    state = AgentState(
        task_id="t1",
        status="done",
        plan=plan,
        budget=_budget(),
        strategy="react",
        model_id="fake-model",
        created_at=datetime.now(UTC),
        updated_at=datetime.now(UTC),
    )
    assert extract_incident_report(state) is None
