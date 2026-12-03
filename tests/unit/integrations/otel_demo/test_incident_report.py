from __future__ import annotations

import pytest

from agentforge.core.errors import IncidentReportRejectedError
from agentforge.integrations.otel_demo.incident_report import build_generate_incident_report_tool


@pytest.mark.asyncio
async def test_rejects_a_report_with_no_observations() -> None:
    _, handler = build_generate_incident_report_tool()
    with pytest.raises(IncidentReportRejectedError):
        await handler(
            {
                "symptoms": ["slow page"],
                "affected_services": ["frontend"],
                "observations": [],
                "confidence": 0.5,
                "recommended_remediation": "investigate further",
            }
        )


@pytest.mark.asyncio
async def test_rejects_a_report_with_no_affected_services() -> None:
    _, handler = build_generate_incident_report_tool()
    with pytest.raises(IncidentReportRejectedError):
        await handler(
            {
                "symptoms": ["slow page"],
                "affected_services": [],
                "observations": ["p95 latency spiked per get_service_health"],
                "confidence": 0.5,
                "recommended_remediation": "investigate further",
            }
        )


@pytest.mark.asyncio
async def test_accepts_a_well_evidenced_report_and_carries_scenario_id() -> None:
    _, handler = build_generate_incident_report_tool(scenario_id="latency-image-slow-load")
    result = await handler(
        {
            "symptoms": ["images load slowly"],
            "affected_services": ["frontend"],
            "observations": ["p95 latency for frontend spiked per get_service_health"],
            "confidence": 0.9,
            "recommended_remediation": "disable imageSlowLoad",
        }
    )

    assert result["scenario_id"] == "latency-image-slow-load"
    assert result["confidence"] == 0.9
