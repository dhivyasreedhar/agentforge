"""The tool-agnostic execution engine: resolves `$ref` arguments, validates input/
output against JSON Schema, enforces permissions/approval/idempotency, runs with a
timeout and bounded exponential-backoff retry, and records an audit trace for every
attempt. Works identically for every `ToolSourceKind` — adapters only ever provide a
`ToolDefinition` + a handler function; nothing here is specific to Python functions,
REST, OpenAPI, MCP, or database tools.
"""

from __future__ import annotations

import asyncio
import random
import time
from datetime import UTC, datetime
from typing import Any

import jsonschema

from agentforge.core.errors import GroundingViolationError, ToolDependencyError, ToolRateLimitError
from agentforge.core.models import (
    ToolDefinition,
    ToolError,
    ToolExecutionStatus,
    ToolExecutionTrace,
    ToolInvocation,
    ToolResult,
)
from agentforge.tools.approval import ApprovalPolicy, AutoDenyApprovalPolicy
from agentforge.tools.invocation_store import InvocationStore
from agentforge.tools.redaction import redact_arguments
from agentforge.tools.registry import ToolRegistry

_REF_PREFIX = "invocation:"


class ToolExecutor:
    def __init__(
        self,
        registry: ToolRegistry,
        *,
        store: InvocationStore | None = None,
        approval_policy: ApprovalPolicy | None = None,
    ) -> None:
        self._registry = registry
        self._store = store if store is not None else InvocationStore()
        self._approval_policy = (
            approval_policy if approval_policy is not None else AutoDenyApprovalPolicy()
        )

    @property
    def store(self) -> InvocationStore:
        return self._store

    async def execute(self, invocation: ToolInvocation) -> ToolResult:
        self._store.record_invocation(invocation)
        registered = self._registry.get(invocation.tool_name)  # raises ToolNotFoundError
        definition = registered.definition
        redacted = redact_arguments(invocation.arguments)

        if definition.idempotent and invocation.idempotency_key is not None:
            cached = self._store.find_by_idempotency_key(invocation.idempotency_key)
            if cached is not None:
                hit = cached.model_copy(
                    update={"invocation_id": invocation.invocation_id, "idempotent_hit": True}
                )
                self._store.record_result(hit)
                return hit

        try:
            resolved_arguments, resolved_refs = self._resolve_arguments(invocation.arguments)
        except GroundingViolationError as exc:
            return self._fail_before_execution(
                invocation, definition, redacted, code="dependency_violation", message=str(exc)
            )

        try:
            jsonschema.validate(instance=resolved_arguments, schema=definition.input_schema)
        except jsonschema.ValidationError as exc:
            return self._fail_before_execution(
                invocation, definition, redacted, code="validation", message=str(exc)
            )

        if definition.permission.requires_approval and not invocation.pre_approved:
            approved = await self._approval_policy.approve(definition, invocation)
            if not approved:
                self._record_trace(invocation, "denied", 1, datetime.now(UTC), redacted, error=None)
                return self._store_failure(
                    invocation,
                    definition,
                    ToolError(
                        code="approval_required",
                        message=f"approval denied for tool {definition.name!r}",
                        retryable=False,
                    ),
                    attempt=1,
                    latency_seconds=0.0,
                    resolved_refs=resolved_refs,
                )

        return await self._run_with_retry(
            invocation, definition, registered.handler, resolved_arguments, resolved_refs, redacted
        )

    async def invoke_many(self, invocations: list[ToolInvocation]) -> dict[str, ToolResult]:
        """Executes `invocations`, running every invocation whose `$ref` arguments
        are all already satisfied in parallel, and only serializing where one
        invocation's arguments actually reference another's output.
        """

        by_id = {inv.invocation_id: inv for inv in invocations}
        depends_on = {
            inv.invocation_id: {
                ref_id
                for ref_id in self._referenced_invocation_ids(inv.arguments)
                if ref_id in by_id
            }
            for inv in invocations
        }
        levels = _topological_levels(depends_on)

        results: dict[str, ToolResult] = {}
        for level in levels:
            level_invocations = [by_id[invocation_id] for invocation_id in level]
            level_results = await asyncio.gather(*(self.execute(inv) for inv in level_invocations))
            for inv, result in zip(level_invocations, level_results, strict=True):
                results[inv.invocation_id] = result
        return results

    async def _run_with_retry(
        self,
        invocation: ToolInvocation,
        definition: ToolDefinition,
        handler: Any,
        resolved_arguments: dict[str, Any],
        resolved_refs: dict[str, str],
        redacted: dict[str, Any],
    ) -> ToolResult:
        max_attempts = definition.max_retries + 1
        attempt = 0
        while True:
            attempt += 1
            started_at = datetime.now(UTC)
            start = time.monotonic()
            try:
                output = await asyncio.wait_for(
                    handler(resolved_arguments), timeout=definition.timeout_seconds
                )
            except TimeoutError:
                latency = time.monotonic() - start
                retryable = attempt < max_attempts
                error = ToolError(
                    code="timeout",
                    message=(
                        f"tool {definition.name!r} timed out after {definition.timeout_seconds}s"
                    ),
                    retryable=retryable,
                )
                self._record_trace(
                    invocation,
                    "retrying" if retryable else "timeout",
                    attempt,
                    started_at,
                    redacted,
                    error=error,
                )
                if not retryable:
                    return self._store_failure(
                        invocation, definition, error, attempt, latency, resolved_refs
                    )
                await self._sleep_backoff(attempt)
                continue
            except ToolRateLimitError as exc:
                latency = time.monotonic() - start
                retryable = attempt < max_attempts
                error = ToolError(
                    code="rate_limited",
                    message=str(exc),
                    retryable=retryable,
                    details={"retry_after_seconds": exc.retry_after_seconds}
                    if exc.retry_after_seconds is not None
                    else {},
                )
                self._record_trace(
                    invocation,
                    "retrying" if retryable else "failed",
                    attempt,
                    started_at,
                    redacted,
                    error=error,
                )
                if not retryable:
                    return self._store_failure(
                        invocation, definition, error, attempt, latency, resolved_refs
                    )
                if exc.retry_after_seconds is not None:
                    await asyncio.sleep(exc.retry_after_seconds)
                else:
                    await self._sleep_backoff(attempt)
                continue
            except Exception as exc:
                latency = time.monotonic() - start
                error = ToolError(code="upstream_error", message=str(exc), retryable=False)
                self._record_trace(invocation, "failed", attempt, started_at, redacted, error=error)
                return self._store_failure(
                    invocation, definition, error, attempt, latency, resolved_refs
                )

            latency = time.monotonic() - start
            output = _strip_nul_bytes(output)
            if definition.output_schema is not None:
                try:
                    jsonschema.validate(instance=output, schema=definition.output_schema)
                except jsonschema.ValidationError as exc:
                    error = ToolError(
                        code="validation",
                        message=f"tool output failed schema validation: {exc}",
                        retryable=False,
                    )
                    self._record_trace(
                        invocation, "failed", attempt, started_at, redacted, error=error
                    )
                    return self._store_failure(
                        invocation, definition, error, attempt, latency, resolved_refs
                    )

            self._record_trace(invocation, "success", attempt, started_at, redacted, error=None)
            result = ToolResult(
                invocation_id=invocation.invocation_id,
                tool_name=definition.name,
                ok=True,
                output=output,
                latency_seconds=latency,
                attempt=attempt,
                resolved_refs=resolved_refs,
            )
            self._store.record_result(result)
            return result

    async def _sleep_backoff(
        self, attempt: int, *, base_delay_seconds: float = 0.5, max_delay_seconds: float = 8.0
    ) -> None:
        delay = min(max_delay_seconds, base_delay_seconds * (2 ** (attempt - 1)))
        await asyncio.sleep(delay * (0.5 + random.random()))

    def _fail_before_execution(
        self,
        invocation: ToolInvocation,
        definition: ToolDefinition,
        redacted: dict[str, Any],
        *,
        code: Any,
        message: str,
    ) -> ToolResult:
        error = ToolError(code=code, message=message, retryable=False)
        self._record_trace(invocation, "failed", 1, datetime.now(UTC), redacted, error=error)
        return self._store_failure(
            invocation, definition, error, attempt=1, latency_seconds=0.0, resolved_refs={}
        )

    def _store_failure(
        self,
        invocation: ToolInvocation,
        definition: ToolDefinition,
        error: ToolError,
        attempt: int,
        latency_seconds: float,
        resolved_refs: dict[str, str],
    ) -> ToolResult:
        result = ToolResult(
            invocation_id=invocation.invocation_id,
            tool_name=definition.name,
            ok=False,
            error=error,
            latency_seconds=latency_seconds,
            attempt=attempt,
            resolved_refs=resolved_refs,
        )
        self._store.record_result(result)
        return result

    def _record_trace(
        self,
        invocation: ToolInvocation,
        status: ToolExecutionStatus,
        attempt: int,
        started_at: datetime,
        redacted_arguments: dict[str, Any],
        *,
        error: ToolError | None,
    ) -> None:
        self._store.record_trace(
            ToolExecutionTrace(
                invocation_id=invocation.invocation_id,
                tool_name=invocation.tool_name,
                status=status,
                started_at=started_at,
                finished_at=datetime.now(UTC),
                attempt=attempt,
                redacted_arguments=redacted_arguments,
                error=error,
            )
        )

    def _resolve_arguments(
        self, arguments: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, str]]:
        resolved: dict[str, Any] = {}
        resolved_refs: dict[str, str] = {}
        for key, value in arguments.items():
            new_value, ref = self._resolve_value(value)
            resolved[key] = new_value
            if ref is not None:
                resolved_refs[key] = ref
        return resolved, resolved_refs

    def _resolve_value(self, value: Any) -> tuple[Any, str | None]:
        if (
            isinstance(value, dict)
            and set(value.keys()) == {"$ref"}
            and isinstance(value["$ref"], str)
        ):
            ref = value["$ref"]
            return self._resolve_ref(ref), ref
        if isinstance(value, dict):
            return {k: self._resolve_value(v)[0] for k, v in value.items()}, None
        if isinstance(value, list):
            return [self._resolve_value(v)[0] for v in value], None
        return value, None

    def _resolve_ref(self, ref: str) -> Any:
        invocation_id, path_parts = _parse_ref(ref)
        result = self._store.get_result(invocation_id)
        if result is None:
            raise GroundingViolationError(
                f"$ref {ref!r} does not resolve to any recorded invocation — a tool call's "
                "output may only be referenced after it has actually run"
            )
        if not result.ok:
            raise GroundingViolationError(
                f"$ref {ref!r} refers to invocation {invocation_id!r}, which failed"
            )
        if not path_parts or path_parts[0] != "output":
            raise GroundingViolationError(f"$ref {ref!r} must reference a path under 'output'")
        node: Any = result.output
        for part in path_parts[1:]:
            if isinstance(node, list):
                if not part.isdigit() or int(part) >= len(node):
                    raise GroundingViolationError(
                        f"$ref {ref!r}: index {part!r} was not found in "
                        f"invocation {invocation_id!r}'s output"
                    )
                node = node[int(part)]
            elif isinstance(node, dict):
                if part not in node:
                    raise GroundingViolationError(
                        f"$ref {ref!r}: field {part!r} was not found in "
                        f"invocation {invocation_id!r}'s output"
                    )
                node = node[part]
            else:
                raise GroundingViolationError(
                    f"$ref {ref!r}: cannot navigate into a non-container value at {part!r}"
                )
        return node

    def _referenced_invocation_ids(self, value: Any) -> set[str]:
        ids: set[str] = set()
        if isinstance(value, dict):
            if set(value.keys()) == {"$ref"} and isinstance(value["$ref"], str):
                invocation_id, _ = _parse_ref(value["$ref"])
                ids.add(invocation_id)
            else:
                for v in value.values():
                    ids |= self._referenced_invocation_ids(v)
        elif isinstance(value, list):
            for item in value:
                ids |= self._referenced_invocation_ids(item)
        return ids


def _strip_nul_bytes(value: Any) -> Any:
    """Postgres's `jsonb`/`text` columns cannot store a literal NUL byte
    (`UntranslatableCharacterError: \\u0000 cannot be converted to text`), and
    real external content a tool hands back (e.g. a raw log line from
    OpenSearch) can genuinely contain one. Stripped here, at the single place
    every tool's output enters the system, rather than patched only at the
    checkpoint-persistence boundary — the same output also flows into
    `EvidenceReference.content` and anywhere else state gets serialized.
    """
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {key: _strip_nul_bytes(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_strip_nul_bytes(item) for item in value]
    return value


def _parse_ref(ref: str) -> tuple[str, list[str]]:
    if not ref.startswith(_REF_PREFIX):
        raise GroundingViolationError(f"malformed $ref (must start with {_REF_PREFIX!r}): {ref!r}")
    rest = ref[len(_REF_PREFIX) :]
    invocation_id, _, path = rest.partition(".")
    if not invocation_id:
        raise GroundingViolationError(f"malformed $ref, missing invocation id: {ref!r}")
    return invocation_id, path.split(".") if path else []


def _topological_levels(depends_on: dict[str, set[str]]) -> list[list[str]]:
    """Groups ids into levels where every id in a level has all its dependencies
    satisfied by a strictly earlier level — the levels run sequentially, the ids
    within a level run in parallel. Raises on a cycle.
    """

    remaining = dict(depends_on)
    levels: list[list[str]] = []
    while remaining:
        ready = sorted(node for node, deps in remaining.items() if not deps)
        if not ready:
            raise ToolDependencyError(
                f"cyclic invocation dependency detected among: {sorted(remaining)}"
            )
        levels.append(ready)
        for node in ready:
            del remaining[node]
        for deps in remaining.values():
            deps.difference_update(ready)
    return levels
