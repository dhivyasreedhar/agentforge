"""Contract tests against the real, running OTel Demo (Phase 5) — pinned tag 3.1.0,
started via `scripts/otel_demo.sh up` (`compose.yaml` + `compose.observability.yaml`).
Skipped by default like every other integration test (`pytest -m integration`); each
also independently skips if its specific backend isn't reachable, since a partial
stack (e.g. Jaeger up but OpenSearch still starting) shouldn't fail unrelated tests.
"""

from __future__ import annotations

import httpx
import pytest

from agentforge.core.config import get_settings
from agentforge.integrations.otel_demo.log_query import build_query_logs_tool
from agentforge.integrations.otel_demo.metric_query import build_query_metrics_tool
from agentforge.integrations.otel_demo.service_dependencies import build_service_dependencies_tool
from agentforge.integrations.otel_demo.service_health import build_service_health_tool
from agentforge.integrations.otel_demo.trace_query import build_search_traces_tool
from agentforge.scenarios.definitions import FAILED_REQUESTS_CART_FAILURE
from agentforge.scenarios.fault_injector import FaultInjector
from agentforge.scenarios.runner import run_scenario


def _reachable(url: str) -> bool:
    try:
        return httpx.get(url, timeout=2.0).status_code < 500
    except httpx.HTTPError:
        return False


@pytest.fixture
def settings():  # type: ignore[no-untyped-def]
    return get_settings()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_search_traces_against_real_jaeger(settings) -> None:  # type: ignore[no-untyped-def]
    if not _reachable(f"{settings.otel_demo_jaeger_url}/jaeger/ui/"):
        pytest.skip("no Jaeger reachable — run scripts/otel_demo.sh up")
    client = httpx.AsyncClient(base_url=str(settings.otel_demo_jaeger_url), timeout=15.0)
    _, handler = build_search_traces_tool(client)
    result = await handler({"service": "frontend"})
    await client.aclose()
    assert "traces" in result


@pytest.mark.integration
@pytest.mark.asyncio
async def test_query_metrics_against_real_prometheus(settings) -> None:  # type: ignore[no-untyped-def]
    if not _reachable(f"{settings.otel_demo_prometheus_url}/-/healthy"):
        pytest.skip("no Prometheus reachable — run scripts/otel_demo.sh up")
    client = httpx.AsyncClient(base_url=str(settings.otel_demo_prometheus_url), timeout=15.0)
    _, handler = build_query_metrics_tool(client)
    result = await handler({"promql": "up"})
    await client.aclose()
    assert result["status"] == "success"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_service_health_against_real_prometheus(settings) -> None:  # type: ignore[no-untyped-def]
    if not _reachable(f"{settings.otel_demo_prometheus_url}/-/healthy"):
        pytest.skip("no Prometheus reachable — run scripts/otel_demo.sh up")
    client = httpx.AsyncClient(base_url=str(settings.otel_demo_prometheus_url), timeout=15.0)
    _, handler = build_service_health_tool(client)
    result = await handler({"service": "frontend"})
    await client.aclose()
    assert result["service"] == "frontend"
    # Regression guard for a real bug live verification caught: the span_metrics
    # connector's actual metric names are traces_span_metrics_* (prefixed), not the
    # bare calls_total/duration_milliseconds originally assumed — the wrong names
    # still return 200 with an empty result, so a non-empty assertion is required
    # to actually catch this, not just a status-code check.
    assert result["request_rate"] != []


@pytest.mark.integration
@pytest.mark.asyncio
async def test_get_service_dependencies_against_real_jaeger(settings) -> None:  # type: ignore[no-untyped-def]
    if not _reachable(f"{settings.otel_demo_jaeger_url}/jaeger/ui/"):
        pytest.skip("no Jaeger reachable — run scripts/otel_demo.sh up")
    client = httpx.AsyncClient(base_url=str(settings.otel_demo_jaeger_url), timeout=15.0)
    _, handler = build_service_dependencies_tool(client)
    result = await handler({})
    await client.aclose()
    assert "dependencies" in result


@pytest.mark.integration
@pytest.mark.asyncio
async def test_query_logs_against_real_opensearch(settings) -> None:  # type: ignore[no-untyped-def]
    if not _reachable(f"{settings.otel_demo_opensearch_url}/_cluster/health"):
        pytest.skip("no OpenSearch reachable — run scripts/otel_demo.sh up")
    client = httpx.AsyncClient(base_url=str(settings.otel_demo_opensearch_url), timeout=15.0)
    _, handler = build_query_logs_tool(client)
    result = await handler({})
    await client.aclose()
    assert "matches" in result


@pytest.mark.integration
@pytest.mark.asyncio
async def test_fault_injection_scenario_against_real_flagd(settings) -> None:  # type: ignore[no-untyped-def]
    if not _reachable(f"{settings.otel_demo_flagd_ofrep_url}/ofrep/v1/configuration"):
        pytest.skip("no flagd reachable — run scripts/otel_demo.sh up")
    if not settings.otel_demo_flagd_config_path.exists():
        pytest.skip("no OTel Demo checkout found — run scripts/otel_demo.sh up")

    ofrep = httpx.AsyncClient(base_url=str(settings.otel_demo_flagd_ofrep_url), timeout=15.0)
    injector = FaultInjector(
        flagd_config_path=settings.otel_demo_flagd_config_path, ofrep_client=ofrep
    )

    async def snapshot(scenario):  # type: ignore[no-untyped-def]
        return {}

    async def investigate(scenario):  # type: ignore[no-untyped-def]
        return "skipped — this contract test only exercises inject/restore, not a full agent run"

    try:
        record, _ = await run_scenario(
            FAILED_REQUESTS_CART_FAILURE,
            injector=injector,
            snapshot_fn=snapshot,
            investigate_fn=investigate,
            experiment_log_path=get_settings().data_dir / "incidents" / "experiments.jsonl",
        )
    finally:
        await ofrep.aclose()

    assert record.restoration_status == "restored"
