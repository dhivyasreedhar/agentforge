"""A simple, configurable routing baseline: an ordered fallback chain of model_ids,
tried in sequence until one succeeds. This is explicitly **not** the adaptive, learned
router — that's adaptive budget-aware execution's research contribution
(`docs/RESEARCH_PLAN.md`); this is the fixed-policy baseline it is compared against.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from agentforge.core.errors import AllRoutesExhaustedError, ModelProviderError
from agentforge.core.models import CompletionResponse, RoutingPolicy


async def apply_routing(
    policy: RoutingPolicy,
    call: Callable[[str], Awaitable[CompletionResponse]],
) -> CompletionResponse:
    """Calls `call(model_id)` for each `model_id` in `policy.model_ids`, in order,
    returning the first successful response. `call` is expected to raise
    `ModelProviderError` (or a subclass) on failure — any other exception propagates
    immediately rather than being treated as "try the next model."
    """

    errors: list[str] = []
    for model_id in policy.model_ids:
        try:
            return await call(model_id)
        except ModelProviderError as exc:
            errors.append(f"{model_id}: {exc}")
    raise AllRoutesExhaustedError(
        f"every model in route {policy.name!r} failed: {'; '.join(errors)}"
    )
