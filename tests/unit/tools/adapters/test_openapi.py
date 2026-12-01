"""Exercises the OpenAPI adapter against a real, vendored snapshot of the public
Swagger Petstore demo spec (see tests/fixtures/openapi/README.md) — a genuine
multi-operation spec, not a fabricated one, with HTTP calls mocked for determinism.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from agentforge.tools.adapters.openapi import build_tools_from_openapi

FIXTURE_PATH = (
    Path(__file__).parent.parent.parent.parent
    / "fixtures"
    / "openapi"
    / "petstore_openapi_3.0.json"
)


@pytest.fixture
def petstore_spec() -> dict[str, object]:
    return json.loads(FIXTURE_PATH.read_text())


def test_real_fixture_is_a_genuine_multi_operation_spec(petstore_spec: dict[str, object]) -> None:
    assert petstore_spec["info"]["title"] == "Swagger Petstore - OpenAPI 3.0"  # type: ignore[index]
    paths = petstore_spec["paths"]  # type: ignore[index]
    assert "/pet/findByStatus" in paths
    assert "/pet/{petId}" in paths


def test_default_include_methods_only_registers_get_operations(
    petstore_spec: dict[str, object],
) -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    )
    tools = build_tools_from_openapi(
        petstore_spec, client=client, base_url="https://petstore3.swagger.io/api/v3"
    )

    names = {d.name for d, _ in tools}
    assert "find_pets_by_status" in names
    assert "get_pet_by_id" in names
    # addPet is a POST — excluded by the default read-only include_methods={"get"}.
    assert "add_pet" not in names


@pytest.mark.asyncio
async def test_registered_operation_calls_the_real_path_with_params(
    petstore_spec: dict[str, object],
) -> None:
    seen: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["query"] = dict(request.url.params)
        return httpx.Response(200, json=[{"id": 1, "name": "doggie", "status": "available"}])

    client = httpx.AsyncClient(
        base_url="https://petstore3.swagger.io/api/v3", transport=httpx.MockTransport(handle)
    )
    tools = build_tools_from_openapi(
        petstore_spec, client=client, base_url="https://petstore3.swagger.io/api/v3"
    )
    by_name = {d.name: h for d, h in tools}

    output = await by_name["find_pets_by_status"]({"status": "available"})
    assert output == {"result": [{"id": 1, "name": "doggie", "status": "available"}]}
    assert seen["path"] == "/api/v3/pet/findByStatus"
    assert seen["query"] == {"status": "available"}


def test_every_registered_tool_is_tagged_openapi(petstore_spec: dict[str, object]) -> None:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))
    )
    tools = build_tools_from_openapi(
        petstore_spec, client=client, base_url="https://petstore3.swagger.io/api/v3"
    )
    assert all("openapi" in d.tags for d, _ in tools)
