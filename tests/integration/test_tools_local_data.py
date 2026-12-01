"""Exercises `source_code_search` and `log_query` against the real data Phase 1
ingestion actually downloaded to `data/raw/` (gitignored, so this only runs where
that data exists — hence marked `integration` rather than a plain unit test).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agentforge.core.config import Settings
from agentforge.core.models import ToolInvocation
from agentforge.integrations.log_query import build_log_query_tool
from agentforge.integrations.source_code_search import build_source_code_search_tool
from agentforge.tools.executor import ToolExecutor
from agentforge.tools.registry import ToolRegistry


def _invocation(tool_name: str, arguments: dict[str, object]) -> ToolInvocation:
    return ToolInvocation(
        invocation_id=f"it-{tool_name}",
        tool_name=tool_name,
        arguments=arguments,
        requested_at=datetime.now(UTC),
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_source_code_search_finds_real_ingested_content(settings: Settings) -> None:
    registry = ToolRegistry()
    registry.register(*build_source_code_search_tool(settings))
    executor = ToolExecutor(registry)

    result = await executor.execute(
        _invocation(
            "source_code_search",
            {"pattern": "sampling", "source": "otel-io-concepts", "max_results": 5},
        )
    )

    assert result.ok is True, result.error
    assert len(result.output["matches"]) > 0
    assert all("otel-io-concepts" in m["path"] for m in result.output["matches"])


@pytest.mark.integration
@pytest.mark.asyncio
async def test_source_code_search_rejects_a_path_traversal_attempt(settings: Settings) -> None:
    registry = ToolRegistry()
    registry.register(*build_source_code_search_tool(settings))
    executor = ToolExecutor(registry)

    result = await executor.execute(
        _invocation("source_code_search", {"pattern": "x", "source": "../../etc"})
    )

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "upstream_error"


@pytest.mark.integration
@pytest.mark.asyncio
async def test_log_query_filters_the_real_structured_linux_log_sample(settings: Settings) -> None:
    registry = ToolRegistry()
    registry.register(*build_log_query_tool(settings))
    executor = ToolExecutor(registry)

    result = await executor.execute(
        _invocation(
            "log_query", {"level": "combo", "component": "sshd(pam_unix)", "max_results": 5}
        )
    )

    assert result.ok is True, result.error
    matches = result.output["matches"]
    assert len(matches) > 0
    assert all(m["Level"] == "combo" for m in matches)
    assert all("sshd(pam_unix)" in m["Component"] for m in matches)
