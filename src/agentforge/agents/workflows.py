"""Reference workflows: ready-made `AgentTask`s for three investigation shapes —
technical documentation investigation (the retrieval infrastructure's stack over
ingested docs, via the `knowledge_retrieval` tool), GitHub issue
investigation (the real `github_issue_get`/`github_commit_list` integrations), and
multi-source engineering question answering (knowledge retrieval + source code
search + log query combined, letting the planner decide which sources are actually
relevant). Each builder only assembles the goal/budget/strategy into an `AgentTask`
— running it through an `AgentOrchestrator` with a real `AgentDependencies` is the
caller's job (see `agents.sdk`/`cli.py`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

from agentforge.core.models import AgentStrategy, AgentTask, Budget

_DEFAULT_BUDGET = Budget(
    total_tokens=200_000, total_usd=Decimal("2.00"), total_seconds=600.0, max_steps=20
)


def _new_task(
    goal: str,
    *,
    model_id: str,
    strategy: AgentStrategy,
    budget: Budget,
    max_replan_rounds: int,
) -> AgentTask:
    return AgentTask(
        task_id=str(uuid4()),
        goal=goal,
        strategy=strategy,
        budget=budget,
        model_id=model_id,
        max_replan_rounds=max_replan_rounds,
        created_at=datetime.now(UTC),
    )


def build_docs_investigation_task(
    question: str,
    *,
    model_id: str,
    strategy: AgentStrategy = "planner_executor_verifier",
    budget: Budget = _DEFAULT_BUDGET,
    max_replan_rounds: int = 3,
) -> AgentTask:
    goal = (
        f"Answer this technical question using the indexed documentation: {question}\n"
        "Use the knowledge_retrieval tool to find relevant passages before answering, "
        "and ground your answer only in passages you actually retrieved."
    )
    return _new_task(
        goal,
        model_id=model_id,
        strategy=strategy,
        budget=budget,
        max_replan_rounds=max_replan_rounds,
    )


def build_github_issue_investigation_task(
    owner: str,
    repo: str,
    issue_number: int,
    *,
    model_id: str,
    strategy: AgentStrategy = "planner_executor_verifier",
    budget: Budget = _DEFAULT_BUDGET,
    max_replan_rounds: int = 3,
) -> AgentTask:
    goal = (
        f"Investigate GitHub issue #{issue_number} in {owner}/{repo}: fetch the issue "
        "with github_issue_get, review related recent commits with github_commit_list, "
        "and produce a concise status/root-cause summary grounded in what you fetched."
    )
    return _new_task(
        goal,
        model_id=model_id,
        strategy=strategy,
        budget=budget,
        max_replan_rounds=max_replan_rounds,
    )


def build_incident_investigation_task(
    symptom: str,
    *,
    model_id: str,
    scenario_id: str | None = None,
    strategy: AgentStrategy = "planner_executor_verifier",
    budget: Budget = _DEFAULT_BUDGET,
    max_replan_rounds: int = 3,
) -> AgentTask:
    """The OTel Demo reference investigation: combines live telemetry,
    documentation, source code, and past investigations, and requires the agent to
    finish with `generate_incident_report` rather than a free-form answer —
    `IncidentReport` rejects a call with no supporting observations. When
    `scenario_id` is set, the investigation is of a deliberately injected fault
    (see `agentforge.scenarios`); omit it for an organic investigation.
    """
    scenario_note = (
        f" You are investigating the deliberately injected scenario {scenario_id!r}."
        if scenario_id
        else ""
    )
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    goal = (
        f"Investigate this symptom in the OTel Demo: {symptom}\n{scenario_note}\n"
        f"The current time is {now}. query_metrics/get_trace need real RFC3339 or "
        "Unix-seconds timestamps, not relative strings or placeholders — compute "
        "them from the current time above (e.g. 15 minutes earlier for a recent "
        "window), or omit start/end entirely for an instant query if you don't "
        "need a range.\n"
        "Use query_metrics, search_traces/get_trace, query_logs, get_service_health, "
        "and get_service_dependencies to gather live telemetry evidence; use "
        "search_source_code and knowledge_retrieval for documentation/source context; "
        "use retrieve_similar_incidents to check whether a past investigation is "
        "relevant. Ground every claim in a real tool result — call out any gap you "
        "could not fill rather than guessing. Finish by calling "
        "generate_incident_report with the symptoms, affected services, your "
        "observations (each citing the tool result it came from), alternative "
        "explanations you considered, your confidence, and a recommended remediation."
    )
    return _new_task(
        goal,
        model_id=model_id,
        strategy=strategy,
        budget=budget,
        max_replan_rounds=max_replan_rounds,
    )


def build_multi_source_qa_task(
    question: str,
    *,
    model_id: str,
    strategy: AgentStrategy = "planner_executor_verifier",
    budget: Budget = _DEFAULT_BUDGET,
    max_replan_rounds: int = 3,
) -> AgentTask:
    goal = (
        "Answer this engineering question by combining whatever sources are relevant "
        "— indexed documentation (knowledge_retrieval), raw ingested source code "
        f"(source_code_search), and structured logs (log_query): {question}\n"
        "Only use evidence you actually retrieved; call out any gap you could not fill "
        "rather than guessing."
    )
    return _new_task(
        goal,
        model_id=model_id,
        strategy=strategy,
        budget=budget,
        max_replan_rounds=max_replan_rounds,
    )
