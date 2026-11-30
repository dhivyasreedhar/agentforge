"""A small async retry-with-backoff helper, used by every connector. Not a new
dependency — generic retry libraries exist, but this is about a dozen lines and
needs one special case (honoring a rate limiter's `retry_after_seconds` instead
of guessing a backoff) that a generic library wouldn't give us for free.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable

from agentforge.core.errors import ConnectorRateLimitError
from agentforge.ingestion.config import RetryPolicy


async def retry_async[T](
    func: Callable[[], Awaitable[T]],
    *,
    policy: RetryPolicy,
    retryable: tuple[type[Exception], ...],
) -> T:
    """Calls `func()`, retrying on any exception type in `retryable` up to
    `policy.max_attempts` times with exponential backoff + jitter. A
    `ConnectorRateLimitError` with `retry_after_seconds` set waits exactly that
    long instead of the exponential schedule, since we know precisely when the
    upstream rate limit resets.
    """

    attempt = 0
    while True:
        attempt += 1
        try:
            return await func()
        except retryable as exc:
            if attempt >= policy.max_attempts:
                raise
            if isinstance(exc, ConnectorRateLimitError) and exc.retry_after_seconds is not None:
                delay = exc.retry_after_seconds
            else:
                delay = min(
                    policy.max_delay_seconds,
                    policy.base_delay_seconds * (2 ** (attempt - 1)),
                )
                delay *= 0.5 + random.random()
            await asyncio.sleep(delay)
