"""Exercises `ToolExecutor` against fake handlers registered directly (no adapter
needed to test the engine itself): invalid-schema input, dependency violations
(fabricated/unresolved `$ref`s), exhausted retries, timeouts, duplicate requests
(idempotency), and unauthorized (approval-required) actions — the exact scenario list
from the Phase 2 request.
"""

from __future__ import annotations

import asyncio
import time
from datetime import UTC, datetime
from typing import Any

import pytest

from agentforge.core.errors import ToolDependencyError, ToolNotFoundError, ToolRateLimitError
from agentforge.core.models import ToolDefinition, ToolInvocation, ToolPermission
from agentforge.tools.approval import AutoApproveApprovalPolicy, AutoDenyApprovalPolicy
from agentforge.tools.executor import ToolExecutor
from agentforge.tools.registry import ToolRegistry


def _definition(
    name: str,
    *,
    input_schema: dict[str, Any] | None = None,
    output_schema: dict[str, Any] | None = None,
    permission: ToolPermission | None = None,
    idempotent: bool = False,
    timeout_seconds: float = 5.0,
    max_retries: int = 2,
) -> ToolDefinition:
    return ToolDefinition(
        name=name,
        description=f"test tool {name}",
        source_kind="python_function",
        input_schema=input_schema or {"type": "object", "properties": {}},
        output_schema=output_schema,
        permission=permission or ToolPermission(level="read_only"),
        idempotent=idempotent,
        timeout_seconds=timeout_seconds,
        max_retries=max_retries,
    )


def _invocation(tool_name: str, arguments: dict[str, Any], **overrides: Any) -> ToolInvocation:
    defaults: dict[str, Any] = {
        "invocation_id": f"inv-{tool_name}-{id(arguments)}",
        "tool_name": tool_name,
        "arguments": arguments,
        "requested_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    return ToolInvocation(**defaults)


@pytest.mark.asyncio
async def test_invalid_input_fails_with_validation_error() -> None:
    registry = ToolRegistry()
    schema = {
        "type": "object",
        "properties": {"x": {"type": "integer"}},
        "required": ["x"],
    }

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    registry.register(_definition("needs_int", input_schema=schema), handler)
    executor = ToolExecutor(registry)

    result = await executor.execute(_invocation("needs_int", {"x": "not an int"}))

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "validation"


@pytest.mark.asyncio
async def test_unresolved_ref_is_a_grounding_violation_not_a_literal() -> None:
    registry = ToolRegistry()
    calls = 0

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"echo": arguments}

    registry.register(_definition("echo_tool"), handler)
    executor = ToolExecutor(registry)

    invocation = _invocation(
        "echo_tool", {"value": {"$ref": "invocation:does-not-exist.output.foo"}}
    )
    result = await executor.execute(invocation)

    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "dependency_violation"
    assert calls == 0, "the handler must never run when a $ref can't be grounded"


@pytest.mark.asyncio
async def test_ref_to_a_failed_invocations_output_is_also_a_grounding_violation() -> None:
    registry = ToolRegistry()

    async def always_fails(arguments: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("upstream boom")

    async def echo(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"echo": arguments}

    registry.register(_definition("failing_tool", max_retries=0), always_fails)
    registry.register(_definition("echo_tool"), echo)
    executor = ToolExecutor(registry)

    failed = await executor.execute(_invocation("failing_tool", {}, invocation_id="inv-a"))
    assert failed.ok is False

    result = await executor.execute(
        _invocation(
            "echo_tool",
            {"value": {"$ref": "invocation:inv-a.output.foo"}},
            invocation_id="inv-b",
        )
    )
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "dependency_violation"


@pytest.mark.asyncio
async def test_a_literal_that_looks_like_a_prior_output_is_never_reinterpreted_as_a_ref() -> None:
    """The anti-fabrication requirement: a plain string argument is passed through
    exactly as given, even if it happens to look like it could be a reference or a
    plausible id — only an explicit `{"$ref": ...}` marker is ever resolved.
    """

    registry = ToolRegistry()
    received: dict[str, Any] = {}

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        received.update(arguments)
        return {"ok": True}

    registry.register(_definition("echo_tool"), handler)
    executor = ToolExecutor(registry)

    literal_value = "invocation:some-id.output.sha"
    result = await executor.execute(_invocation("echo_tool", {"sha": literal_value}))

    assert result.ok is True
    assert received["sha"] == literal_value


@pytest.mark.asyncio
async def test_failed_tool_exhausts_bounded_retries_with_exponential_backoff() -> None:
    registry = ToolRegistry()
    calls = 0

    async def always_rate_limited(arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        raise ToolRateLimitError("rate limited", retry_after_seconds=0.01)

    registry.register(_definition("flaky", max_retries=2), always_rate_limited)
    executor = ToolExecutor(registry)

    result = await executor.execute(_invocation("flaky", {}))

    assert calls == 3, "max_retries=2 means 3 total attempts"
    assert result.ok is False
    assert result.attempt == 3
    assert result.error is not None
    assert result.error.code == "rate_limited"
    assert result.error.retryable is False


@pytest.mark.asyncio
async def test_timeout_is_retried_then_fails_as_timeout() -> None:
    registry = ToolRegistry()
    calls = 0

    async def always_slow(arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        await asyncio.sleep(10)
        return {}

    registry.register(_definition("slow", timeout_seconds=0.02, max_retries=1), always_slow)
    executor = ToolExecutor(registry)

    result = await executor.execute(_invocation("slow", {}))

    assert calls == 2
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "timeout"


@pytest.mark.asyncio
async def test_duplicate_idempotent_request_is_served_from_cache_without_rerunning() -> None:
    registry = ToolRegistry()
    calls = 0

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"call_number": calls}

    registry.register(_definition("idempotent_tool", idempotent=True), handler)
    executor = ToolExecutor(registry)

    first = await executor.execute(
        _invocation("idempotent_tool", {}, invocation_id="inv-1", idempotency_key="same-key")
    )
    second = await executor.execute(
        _invocation("idempotent_tool", {}, invocation_id="inv-2", idempotency_key="same-key")
    )

    assert calls == 1
    assert first.idempotent_hit is False
    assert second.idempotent_hit is True
    assert second.output == first.output
    assert second.invocation_id == "inv-2"


@pytest.mark.asyncio
async def test_write_tool_without_approval_is_denied_by_default() -> None:
    registry = ToolRegistry()
    calls = 0

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {}

    registry.register(
        _definition(
            "dangerous_write", permission=ToolPermission(level="write", requires_approval=True)
        ),
        handler,
    )
    executor = ToolExecutor(registry)  # default AutoDenyApprovalPolicy

    result = await executor.execute(_invocation("dangerous_write", {}))

    assert calls == 0
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "approval_required"


@pytest.mark.asyncio
async def test_write_tool_runs_when_pre_approved_or_policy_approves() -> None:
    registry = ToolRegistry()

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"done": True}

    registry.register(
        _definition("write_tool", permission=ToolPermission(level="write", requires_approval=True)),
        handler,
    )

    executor = ToolExecutor(registry, approval_policy=AutoDenyApprovalPolicy())
    pre_approved_result = await executor.execute(_invocation("write_tool", {}, pre_approved=True))
    assert pre_approved_result.ok is True

    approving_executor = ToolExecutor(registry, approval_policy=AutoApproveApprovalPolicy())
    policy_approved_result = await approving_executor.execute(_invocation("write_tool", {}))
    assert policy_approved_result.ok is True


@pytest.mark.asyncio
async def test_output_schema_violation_fails_without_retrying() -> None:
    registry = ToolRegistry()
    calls = 0
    output_schema = {
        "type": "object",
        "properties": {"n": {"type": "integer"}},
        "required": ["n"],
    }

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"n": "not an integer"}

    registry.register(
        _definition("bad_output", output_schema=output_schema, max_retries=2), handler
    )
    executor = ToolExecutor(registry)

    result = await executor.execute(_invocation("bad_output", {}))

    assert calls == 1, "a schema-invalid output must not be retried"
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "validation"


@pytest.mark.asyncio
async def test_output_containing_a_nul_byte_is_sanitized_before_being_stored() -> None:
    registry = ToolRegistry()

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"log_line": "boot sequence\x00corrupted", "nested": {"lines": ["a\x00b", "c"]}}

    registry.register(_definition("raw_log_query"), handler)
    executor = ToolExecutor(registry)

    result = await executor.execute(_invocation("raw_log_query", {}))

    assert result.ok is True
    assert "\x00" not in result.output["log_line"]
    assert result.output["log_line"] == "boot sequencecorrupted"
    assert result.output["nested"]["lines"] == ["ab", "c"]


@pytest.mark.asyncio
async def test_ref_can_index_into_a_list_valued_output_field() -> None:
    registry = ToolRegistry()

    async def producer(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"commits": [{"sha": "first-sha"}, {"sha": "second-sha"}]}

    received: dict[str, Any] = {}

    async def consumer(arguments: dict[str, Any]) -> dict[str, Any]:
        received.update(arguments)
        return {"ok": True}

    registry.register(_definition("list_producer"), producer)
    registry.register(_definition("consumer"), consumer)
    executor = ToolExecutor(registry)

    produced = await executor.execute(_invocation("list_producer", {}, invocation_id="p1"))
    assert produced.ok is True

    result = await executor.execute(
        _invocation(
            "consumer",
            {"sha": {"$ref": "invocation:p1.output.commits.0.sha"}},
            invocation_id="c1",
        )
    )
    assert result.ok is True
    assert received["sha"] == "first-sha"


@pytest.mark.asyncio
async def test_ref_with_out_of_range_list_index_is_a_grounding_violation() -> None:
    registry = ToolRegistry()

    async def producer(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"items": ["only-one"]}

    registry.register(_definition("list_producer"), producer)
    executor = ToolExecutor(registry)

    await executor.execute(_invocation("list_producer", {}, invocation_id="p1"))
    result = await executor.execute(
        _invocation("list_producer", {"x": {"$ref": "invocation:p1.output.items.5"}})
    )
    assert result.ok is False
    assert result.error is not None
    assert result.error.code == "dependency_violation"


@pytest.mark.asyncio
async def test_unknown_tool_name_raises_tool_not_found_error() -> None:
    executor = ToolExecutor(ToolRegistry())
    with pytest.raises(ToolNotFoundError):
        await executor.execute(_invocation("no_such_tool", {}))


@pytest.mark.asyncio
async def test_invoke_many_runs_independent_invocations_in_parallel() -> None:
    registry = ToolRegistry()

    async def slow_tool(arguments: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0.2)
        return {}

    registry.register(_definition("slow_a"), slow_tool)
    registry.register(_definition("slow_b"), slow_tool)
    executor = ToolExecutor(registry)

    start = time.monotonic()
    results = await executor.invoke_many(
        [
            _invocation("slow_a", {}, invocation_id="a"),
            _invocation("slow_b", {}, invocation_id="b"),
        ]
    )
    elapsed = time.monotonic() - start

    assert all(r.ok for r in results.values())
    assert elapsed < 0.35, "two independent 0.2s calls should overlap, not run serially (~0.4s)"


@pytest.mark.asyncio
async def test_invoke_many_resolves_a_ref_between_dependent_invocations() -> None:
    registry = ToolRegistry()

    async def producer(arguments: dict[str, Any]) -> dict[str, Any]:
        return {"commit_sha": "abc123"}

    received: dict[str, Any] = {}

    async def consumer(arguments: dict[str, Any]) -> dict[str, Any]:
        received.update(arguments)
        return {"ok": True}

    registry.register(_definition("producer"), producer)
    registry.register(_definition("consumer"), consumer)
    executor = ToolExecutor(registry)

    results = await executor.invoke_many(
        [
            _invocation("producer", {}, invocation_id="p1"),
            _invocation(
                "consumer",
                {"sha": {"$ref": "invocation:p1.output.commit_sha"}},
                invocation_id="c1",
            ),
        ]
    )

    assert results["p1"].ok is True
    assert results["c1"].ok is True
    assert received["sha"] == "abc123"
    assert results["c1"].resolved_refs == {"sha": "invocation:p1.output.commit_sha"}


@pytest.mark.asyncio
async def test_invoke_many_raises_on_a_cyclic_dependency() -> None:
    registry = ToolRegistry()

    async def handler(arguments: dict[str, Any]) -> dict[str, Any]:
        return {}

    registry.register(_definition("tool_a"), handler)
    registry.register(_definition("tool_b"), handler)
    executor = ToolExecutor(registry)

    with pytest.raises(ToolDependencyError):
        await executor.invoke_many(
            [
                _invocation(
                    "tool_a",
                    {"x": {"$ref": "invocation:b.output.y"}},
                    invocation_id="a",
                ),
                _invocation(
                    "tool_b",
                    {"y": {"$ref": "invocation:a.output.x"}},
                    invocation_id="b",
                ),
            ]
        )
