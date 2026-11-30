from __future__ import annotations

import pytest

from agentforge.core.errors import ConnectorRateLimitError, ConnectorTransientError
from agentforge.ingestion.config import RetryPolicy
from agentforge.ingestion.retry import retry_async


@pytest.mark.asyncio
async def test_retries_then_succeeds() -> None:
    attempts = 0

    async def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise ConnectorTransientError("transient failure")
        return "ok"

    policy = RetryPolicy(max_attempts=5, base_delay_seconds=0.0, max_delay_seconds=0.0)
    result = await retry_async(flaky, policy=policy, retryable=(ConnectorTransientError,))

    assert result == "ok"
    assert attempts == 3


@pytest.mark.asyncio
async def test_raises_after_exhausting_attempts() -> None:
    async def always_fails() -> str:
        raise ConnectorTransientError("still failing")

    policy = RetryPolicy(max_attempts=2, base_delay_seconds=0.0, max_delay_seconds=0.0)

    with pytest.raises(ConnectorTransientError):
        await retry_async(always_fails, policy=policy, retryable=(ConnectorTransientError,))


@pytest.mark.asyncio
async def test_non_retryable_exception_propagates_immediately() -> None:
    attempts = 0

    async def fails_with_value_error() -> str:
        nonlocal attempts
        attempts += 1
        raise ValueError("not retryable")

    policy = RetryPolicy(max_attempts=5, base_delay_seconds=0.0, max_delay_seconds=0.0)

    with pytest.raises(ValueError, match="not retryable"):
        await retry_async(
            fails_with_value_error, policy=policy, retryable=(ConnectorTransientError,)
        )
    assert attempts == 1


@pytest.mark.asyncio
async def test_rate_limit_error_waits_the_specified_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("agentforge.ingestion.retry.asyncio.sleep", fake_sleep)

    attempts = 0

    async def rate_limited_then_ok() -> str:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise ConnectorRateLimitError("rate limited", retry_after_seconds=42.0)
        return "ok"

    policy = RetryPolicy(max_attempts=3, base_delay_seconds=0.0, max_delay_seconds=0.0)
    result = await retry_async(
        rate_limited_then_ok, policy=policy, retryable=(ConnectorRateLimitError,)
    )

    assert result == "ok"
    assert sleeps == [42.0]
