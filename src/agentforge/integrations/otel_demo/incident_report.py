"""`generate_incident_report` — a deterministic validator/formatter, not another
free-form model call: it takes the investigation's own evidence as explicit typed
arguments and either returns a validated `IncidentReport` or raises
`IncidentReportRejectedError`. A root-cause narrative with no supporting
observations or no named affected service is refused outright — the same
anti-fabrication boundary-gate pattern as the memory subsystem's
`MemoryWriteRejectedError` and the agent engine's `GroundingViolationError`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from agentforge.core.errors import IncidentReportRejectedError
from agentforge.core.models import IncidentReport, ToolDefinition, ToolPermission
from agentforge.tools.adapters.python_function import build_python_function_tool
from agentforge.tools.registry import ToolHandler


def build_generate_incident_report_tool(
    *, scenario_id: str | None = None
) -> tuple[ToolDefinition, ToolHandler]:
    async def generate_incident_report(
        symptoms: list[str],
        affected_services: list[str],
        observations: list[str],
        confidence: float,
        recommended_remediation: str,
        alternative_explanations: list[str] | None = None,
    ) -> dict[str, Any]:
        if not observations:
            raise IncidentReportRejectedError(
                "generate_incident_report rejected: no observations — a root-cause "
                "report must cite at least one real piece of evidence."
            )
        if not affected_services:
            raise IncidentReportRejectedError(
                "generate_incident_report rejected: no affected_services named."
            )
        report = IncidentReport(
            symptoms=symptoms,
            affected_services=affected_services,
            observations=observations,
            alternative_explanations=alternative_explanations or [],
            confidence=confidence,
            recommended_remediation=recommended_remediation,
            scenario_id=scenario_id,
            generated_at=datetime.now(UTC),
        )
        return report.model_dump(mode="json")

    return build_python_function_tool(
        generate_incident_report,
        name="generate_incident_report",
        description=(
            "Produce the final evidence-backed root-cause report for this investigation. "
            "All of symptoms, affected_services, observations, confidence, and "
            "recommended_remediation are required — never omit one. symptoms: the "
            "user-observed symptom(s) being investigated (often just restating the "
            "goal's own symptom text). affected_services: the real service name(s) "
            "your evidence points to. observations: each a concrete finding citing "
            "the tool result it came from. Rejected if observations or "
            "affected_services is empty."
        ),
        permission=ToolPermission(level="read_only"),
        output_model=IncidentReport,
        timeout_seconds=5.0,
        tags=["otel_demo", "report"],
    )
