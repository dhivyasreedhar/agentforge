"""Rate-limit handling. `MinIntervalLimiter` is a generic pacing limiter for
connectors with no API-provided rate-limit signal (git, local filesystem).
`GitHubRateLimiter` is adaptive: it reads GitHub's real `X-RateLimit-Remaining`/
`X-RateLimit-Reset` response headers and only waits when actually close to the
limit, rather than pacing every request against a guessed fixed interval.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Mapping


class MinIntervalLimiter:
    """Ensures at least `min_interval_seconds` between successive `wait()` calls."""

    def __init__(self, min_interval_seconds: float) -> None:
        self._min_interval = min_interval_seconds
        self._lock = asyncio.Lock()
        self._last_call: float | None = None

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            if self._last_call is not None:
                elapsed = now - self._last_call
                if elapsed < self._min_interval:
                    await asyncio.sleep(self._min_interval - elapsed)
            self._last_call = time.monotonic()


class GitHubRateLimiter:
    """Tracks GitHub's rate-limit response headers across calls on one client."""

    def __init__(self, *, min_remaining: int = 1) -> None:
        self._min_remaining = min_remaining
        self._lock = asyncio.Lock()
        self._remaining: int | None = None
        self._reset_at_epoch: float | None = None

    def update_from_headers(self, headers: Mapping[str, str]) -> None:
        remaining = headers.get("x-ratelimit-remaining")
        reset = headers.get("x-ratelimit-reset")
        if remaining is not None:
            with contextlib.suppress(ValueError):
                self._remaining = int(remaining)
        if reset is not None:
            with contextlib.suppress(ValueError):
                self._reset_at_epoch = float(reset)

    def seconds_until_reset(self) -> float:
        if self._reset_at_epoch is None:
            return 0.0
        return max(0.0, self._reset_at_epoch - time.time())

    @property
    def remaining(self) -> int | None:
        return self._remaining

    async def wait_if_needed(self) -> None:
        """Called before each request. Waits until reset only when we're at or
        below `min_remaining` — on a fresh client (no headers seen yet) this is a
        no-op, exactly as it should be.
        """

        async with self._lock:
            if self._remaining is not None and self._remaining <= self._min_remaining:
                delay = self.seconds_until_reset()
                if delay > 0:
                    await asyncio.sleep(delay)
