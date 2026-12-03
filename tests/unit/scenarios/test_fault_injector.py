from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from agentforge.scenarios.definitions import (
    CONFIGURATION_ERROR_PRODUCT_CATALOG_FAILURE,
    FAILED_REQUESTS_CART_FAILURE,
)
from agentforge.scenarios.fault_injector import FaultInjector

_FLAGD_CONFIG = {
    "flags": {
        "cartFailure": {"defaultVariant": "off", "variants": {"off": 0, "on": 1}},
        "productCatalogFailure": {
            "defaultVariant": "off",
            "variants": {"off": False, "on": True},
            "targeting": {"if": [{"==": [{"var": "product_id"}, "OLJCESPC7Z"]}, "off", "off"]},
        },
    }
}


def _write_config(path: Path) -> None:
    path.write_text(json.dumps(_FLAGD_CONFIG))


def _ofrep_client(config_path: Path) -> httpx.AsyncClient:
    """A fake OFREP server that evaluates straight from the same file the
    injector writes — close enough to flagd's real file-provider behavior
    (it re-reads the file on every evaluation) to prove activate/restore
    actually change what gets evaluated.
    """

    def handle(request: httpx.Request) -> httpx.Response:
        flag_key = request.url.path.rsplit("/", 1)[-1]
        config = json.loads(config_path.read_text())
        flag = config["flags"][flag_key]
        variant = flag["targeting"]["if"][1] if "targeting" in flag else flag["defaultVariant"]
        value = flag["variants"][variant]
        return httpx.Response(200, json={"key": flag_key, "value": value, "variant": variant})

    return httpx.AsyncClient(
        base_url="http://flagd.local:8016", transport=httpx.MockTransport(handle)
    )


@pytest.mark.asyncio
async def test_activate_and_restore_a_default_variant_flag(tmp_path: Path) -> None:
    config_path = tmp_path / "demo.flagd.json"
    _write_config(config_path)
    injector = FaultInjector(flagd_config_path=config_path, ofrep_client=_ofrep_client(config_path))

    record = await injector.activate(FAILED_REQUESTS_CART_FAILURE, "on")
    assert json.loads(config_path.read_text())["flags"]["cartFailure"]["defaultVariant"] == "on"

    restored = await injector.restore(FAILED_REQUESTS_CART_FAILURE, record)
    assert restored.restoration_status == "restored"
    assert restored.restored_at is not None
    assert json.loads(config_path.read_text())["flags"]["cartFailure"]["defaultVariant"] == "off"


@pytest.mark.asyncio
async def test_activate_and_restore_a_targeting_rule_flag(tmp_path: Path) -> None:
    config_path = tmp_path / "demo.flagd.json"
    _write_config(config_path)
    injector = FaultInjector(flagd_config_path=config_path, ofrep_client=_ofrep_client(config_path))

    await injector.activate(CONFIGURATION_ERROR_PRODUCT_CATALOG_FAILURE, "on")
    patched = json.loads(config_path.read_text())
    assert patched["flags"]["productCatalogFailure"]["targeting"]["if"][1] == "on"

    restored = await injector.restore(CONFIGURATION_ERROR_PRODUCT_CATALOG_FAILURE)
    assert restored.restoration_status == "restored"
    reverted = json.loads(config_path.read_text())
    assert reverted["flags"]["productCatalogFailure"]["targeting"]["if"][1] == "off"


@pytest.mark.asyncio
async def test_restore_without_a_prior_record_still_works(tmp_path: Path) -> None:
    config_path = tmp_path / "demo.flagd.json"
    _write_config(config_path)
    injector = FaultInjector(flagd_config_path=config_path, ofrep_client=_ofrep_client(config_path))

    record = await injector.restore(FAILED_REQUESTS_CART_FAILURE)

    assert record.restoration_status == "restored"
    assert record.scenario_id == FAILED_REQUESTS_CART_FAILURE.scenario_id
