"""Real calls against a local Ollama server (`llama3.2:3b`, verified present on the
development machine this session — see docs/progress-log.md). Skipped automatically
if no local OpenAI-compatible server is reachable at `settings.local_model_base_url`,
and skipped by default like every other integration test (`pytest -m integration`).
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from agentforge.core.config import Settings
from agentforge.core.errors import ContextLengthExceededError
from agentforge.core.models import CompletionMessage, CompletionRequest, StructuredOutputSpec
from agentforge.models.capability_registry import ModelCapabilityRegistry
from agentforge.models.comparison import load_comparison_tasks, run_comparison_suite
from agentforge.models.gateway import ModelGateway
from agentforge.models.providers.local_openai_compatible import (
    LocalOpenAICompatibleProvider,
    build_local_model_client,
)

MODEL_ID = "llama3.2:3b"
REGISTRY_PATH = Path("configs/models/registry.yaml")


def _local_server_reachable(settings: Settings) -> bool:
    try:
        response = httpx.get(f"{settings.local_model_base_url}/models", timeout=2.0)
        return response.status_code == 200
    except httpx.HTTPError:
        return False


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)


@pytest.fixture
def skip_unless_local_server(settings: Settings) -> None:
    if not _local_server_reachable(settings):
        pytest.skip("no local OpenAI-compatible server reachable at local_model_base_url")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_chat_completion(settings: Settings, skip_unless_local_server: None) -> None:
    registry = ModelCapabilityRegistry.from_yaml(REGISTRY_PATH)
    client = build_local_model_client(settings)
    provider = LocalOpenAICompatibleProvider(client=client, registry=registry)
    gateway = ModelGateway({"local": provider}, registry)

    try:
        response = await gateway.complete(
            CompletionRequest(
                messages=[CompletionMessage(role="user", content="Say exactly: hello world")],
                model_id=MODEL_ID,
                max_tokens=20,
            )
        )
        assert "hello" in response.text.lower()
        assert response.usage.prompt_tokens > 0
        assert response.usage.completion_tokens > 0
        assert response.cost.amount_usd == 0  # no hosted price configured for a local model
    finally:
        await client.aclose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_streaming_reports_final_usage(
    settings: Settings, skip_unless_local_server: None
) -> None:
    registry = ModelCapabilityRegistry.from_yaml(REGISTRY_PATH)
    client = build_local_model_client(settings)
    provider = LocalOpenAICompatibleProvider(client=client, registry=registry)
    gateway = ModelGateway({"local": provider}, registry)

    try:
        text = ""
        final_usage = None
        async for chunk in gateway.stream(
            CompletionRequest(
                messages=[CompletionMessage(role="user", content="Count 1 to 5")],
                model_id=MODEL_ID,
                max_tokens=30,
            )
        ):
            text += chunk.delta_text
            if chunk.usage is not None:
                final_usage = chunk.usage
        assert text.strip() != ""
        assert final_usage is not None
        assert final_usage.completion_tokens > 0
    finally:
        await client.aclose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_structured_output(settings: Settings, skip_unless_local_server: None) -> None:
    registry = ModelCapabilityRegistry.from_yaml(REGISTRY_PATH)
    client = build_local_model_client(settings)
    provider = LocalOpenAICompatibleProvider(client=client, registry=registry)
    gateway = ModelGateway({"local": provider}, registry)

    try:
        response = await gateway.complete(
            CompletionRequest(
                messages=[
                    CompletionMessage(role="user", content="Give me a person named Bob, age 42.")
                ],
                model_id=MODEL_ID,
                response_format=StructuredOutputSpec(
                    json_schema={
                        "type": "object",
                        "properties": {"name": {"type": "string"}, "age": {"type": "integer"}},
                        "required": ["name", "age"],
                    }
                ),
            )
        )
        assert response.structured_output is not None
        assert "name" in response.structured_output
        assert "age" in response.structured_output
    finally:
        await client.aclose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_context_window_guard_against_the_real_registered_context_size(
    settings: Settings, skip_unless_local_server: None
) -> None:
    registry = ModelCapabilityRegistry.from_yaml(REGISTRY_PATH)
    client = build_local_model_client(settings)
    provider = LocalOpenAICompatibleProvider(client=client, registry=registry)
    gateway = ModelGateway({"local": provider}, registry)

    try:
        huge = CompletionMessage(role="user", content="x" * 2_000_000)
        with pytest.raises(ContextLengthExceededError):
            await gateway.complete(CompletionRequest(messages=[huge], model_id=MODEL_ID))
    finally:
        await client.aclose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_real_comparison_suite_records_real_latency_usage_and_hardware(
    settings: Settings, skip_unless_local_server: None
) -> None:
    """Real results from this run are what's recorded in docs/MODEL_COMPARISON.md —
    this test only checks the mechanism actually produces real, well-shaped data, not
    that every task passes (the tool-selection task's reliability is itself the
    honestly-reported finding, not an assertion this test enforces).
    """

    registry = ModelCapabilityRegistry.from_yaml(REGISTRY_PATH)
    client = build_local_model_client(settings)
    provider = LocalOpenAICompatibleProvider(client=client, registry=registry)
    tasks = load_comparison_tasks(Path("configs/eval/model_comparison_tasks.yaml"))

    try:
        results = await run_comparison_suite(provider, MODEL_ID, tasks)
        assert len(results) == len(tasks)
        for result in results:
            assert result.local_hardware is not None
            assert "platform" in result.local_hardware
            if result.usage is not None and result.latency_seconds and result.latency_seconds > 0:
                assert result.local_tokens_per_second is not None
    finally:
        await client.aclose()
