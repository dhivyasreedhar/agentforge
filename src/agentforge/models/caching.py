"""Opt-in response caching for the Model Gateway. Applies to `complete()` only — a
streamed response can't be meaningfully replayed from a cache entry without changing
its shape, so `stream()` never consults the cache. Caching a non-deterministic model
call is the caller's decision (enabled via `GatewayConfig.cache_enabled`); this module
only provides the mechanism, not a judgment about when it's semantically safe.
"""

from __future__ import annotations

import hashlib
import time
from typing import Protocol, runtime_checkable

from agentforge.core.models import CompletionRequest, CompletionResponse


def cache_key(request: CompletionRequest) -> str:
    """A stable key over everything that affects the output — deliberately excludes
    nothing: two requests differing only in, say, `temperature` must miss each other.
    """

    return hashlib.sha256(request.model_dump_json().encode("utf-8")).hexdigest()


@runtime_checkable
class ResponseCache(Protocol):
    def get(self, key: str) -> CompletionResponse | None: ...

    def set(self, key: str, response: CompletionResponse, *, ttl_seconds: float) -> None: ...


class InMemoryResponseCache:
    """Not shared across processes, not persisted — proportional to this phase, where
    exactly one caller (the Gateway, in-process) exists. A real shared cache (Redis) is
    future work once something needs cache hits to survive a process restart or be
    shared across workers.
    """

    def __init__(self) -> None:
        self._entries: dict[str, tuple[CompletionResponse, float]] = {}

    def get(self, key: str) -> CompletionResponse | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        response, expires_at = entry
        if time.monotonic() >= expires_at:
            del self._entries[key]
            return None
        return response

    def set(self, key: str, response: CompletionResponse, *, ttl_seconds: float) -> None:
        self._entries[key] = (response, time.monotonic() + ttl_seconds)
