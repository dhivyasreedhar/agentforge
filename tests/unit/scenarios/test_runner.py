from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from agentforge.core.models import GoldenScenario
from agentforge.scenarios.definitions import FAILED_REQUESTS_CART_FAILURE
from agentforge.scenarios.fault_injector import FaultInjector
from agentforge.scenarios.runner import run_scenario

_FLAGD_CONFIG = {
    "flags": {
        "cartFailure": {
            "defaultVariant": "off",
            # Mirrors this flag's real variant set (percentage-valued, no "on") —
            # confirmed live against flagd in Phase 10; `FAILED_REQUESTS_CART_FAILURE`
            # requests "100%", not "on".
            "variants": {"off": 0, "100%": 1},
        }
    }
}


def _ofrep_client(config_path: Path) -> httpx.AsyncClient:
    def handle(request: httpx.Request) -> httpx.Response:
        config = json.loads(config_path.read_text())
        flag = config["flags"]["cartFailure"]
        return httpx.Response(
            200,
            json={
                "value": flag["variants"][flag["defaultVariant"]],
                "variant": flag["defaultVariant"],
            },
        )

    return httpx.AsyncClient(
        base_url="http://flagd.local:8016", transport=httpx.MockTransport(handle)
    )


@pytest.mark.asyncio
async def test_run_scenario_activates_investigates_and_restores(tmp_path: Path) -> None:
    config_path = tmp_path / "demo.flagd.json"
    config_path.write_text(json.dumps(_FLAGD_CONFIG))
    injector = FaultInjector(flagd_config_path=config_path, ofrep_client=_ofrep_client(config_path))
    log_path = tmp_path / "experiments.jsonl"

    seen_variant_during_investigation: dict[str, str] = {}

    async def snapshot(scenario: GoldenScenario) -> dict[str, Any]:
        return {
            "variant": json.loads(config_path.read_text())["flags"]["cartFailure"]["defaultVariant"]
        }

    async def investigate(scenario: GoldenScenario) -> str:
        seen_variant_during_investigation["variant"] = json.loads(config_path.read_text())["flags"][
            "cartFailure"
        ]["defaultVariant"]
        return "investigated"

    record, result = await run_scenario(
        FAILED_REQUESTS_CART_FAILURE,
        injector=injector,
        snapshot_fn=snapshot,
        investigate_fn=investigate,
        experiment_log_path=log_path,
    )

    assert result == "investigated"
    assert seen_variant_during_investigation["variant"] == "100%"
    assert record.restoration_status == "restored"
    assert record.baseline_telemetry == {"variant": "off"}
    assert record.observed_telemetry == {"variant": "100%"}
    assert json.loads(config_path.read_text())["flags"]["cartFailure"]["defaultVariant"] == "off"

    logged = [json.loads(line) for line in log_path.read_text().splitlines()]
    assert len(logged) == 1
    assert logged[0]["scenario_id"] == FAILED_REQUESTS_CART_FAILURE.scenario_id


@pytest.mark.asyncio
async def test_run_scenario_restores_even_when_investigation_crashes(tmp_path: Path) -> None:
    config_path = tmp_path / "demo.flagd.json"
    config_path.write_text(json.dumps(_FLAGD_CONFIG))
    injector = FaultInjector(flagd_config_path=config_path, ofrep_client=_ofrep_client(config_path))
    log_path = tmp_path / "experiments.jsonl"

    async def snapshot(scenario: GoldenScenario) -> dict[str, Any]:
        return {}

    async def investigate(scenario: GoldenScenario) -> str:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        await run_scenario(
            FAILED_REQUESTS_CART_FAILURE,
            injector=injector,
            snapshot_fn=snapshot,
            investigate_fn=investigate,
            experiment_log_path=log_path,
        )

    assert json.loads(config_path.read_text())["flags"]["cartFailure"]["defaultVariant"] == "off"
    logged = [json.loads(line) for line in log_path.read_text().splitlines()]
    assert len(logged) == 1
    assert logged[0]["restoration_status"] == "restored"
