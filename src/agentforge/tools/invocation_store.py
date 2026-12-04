"""In-memory record of every invocation this process has executed: its request, its
result, and its execution trace(s) (one per attempt). Backs both idempotency (look up
a prior result by key before re-running) and `$ref` resolution (look up a prior
invocation's output by id) — no persistent database backing this yet; a real
DB-backed store is future work once something needs invocations to survive a
process restart.
"""

from __future__ import annotations

from agentforge.core.models import ToolExecutionTrace, ToolInvocation, ToolResult


class InvocationStore:
    """Not thread-safe beyond Python's GIL — fine for a single-process executor."""

    def __init__(self) -> None:
        self._invocations: dict[str, ToolInvocation] = {}
        self._results: dict[str, ToolResult] = {}
        self._traces: dict[str, list[ToolExecutionTrace]] = {}
        self._idempotency_index: dict[str, str] = {}

    def record_invocation(self, invocation: ToolInvocation) -> None:
        self._invocations[invocation.invocation_id] = invocation

    def record_trace(self, trace: ToolExecutionTrace) -> None:
        self._traces.setdefault(trace.invocation_id, []).append(trace)

    def record_result(self, result: ToolResult) -> None:
        self._results[result.invocation_id] = result
        invocation = self._invocations.get(result.invocation_id)
        if invocation is not None and invocation.idempotency_key is not None and result.ok:
            self._idempotency_index[invocation.idempotency_key] = result.invocation_id

    def get_result(self, invocation_id: str) -> ToolResult | None:
        return self._results.get(invocation_id)

    def get_invocation(self, invocation_id: str) -> ToolInvocation | None:
        return self._invocations.get(invocation_id)

    def get_traces(self, invocation_id: str) -> list[ToolExecutionTrace]:
        return list(self._traces.get(invocation_id, []))

    def find_by_idempotency_key(self, key: str) -> ToolResult | None:
        invocation_id = self._idempotency_index.get(key)
        return self._results.get(invocation_id) if invocation_id is not None else None
