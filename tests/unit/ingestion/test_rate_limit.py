from __future__ import annotations

import time

import pytest

from agentforge.ingestion.rate_limit import GitHubRateLimiter, MinIntervalLimiter


@pytest.mark.asyncio
async def test_min_interval_limiter_paces_calls() -> None:
    limiter = MinIntervalLimiter(min_interval_seconds=0.05)
    start = time.monotonic()
    await limiter.wait()
    await limiter.wait()
    elapsed = time.monotonic() - start
    assert elapsed >= 0.05


@pytest.mark.asyncio
async def test_github_rate_limiter_is_a_noop_before_any_headers_seen() -> None:
    limiter = GitHubRateLimiter()
    start = time.monotonic()
    await limiter.wait_if_needed()
    assert time.monotonic() - start < 0.05


def test_github_rate_limiter_tracks_remaining_from_headers() -> None:
    limiter = GitHubRateLimiter()
    limiter.update_from_headers({"x-ratelimit-remaining": "42", "x-ratelimit-reset": "9999999999"})
    assert limiter.remaining == 42


def test_github_rate_limiter_ignores_malformed_headers() -> None:
    limiter = GitHubRateLimiter()
    limiter.update_from_headers({"x-ratelimit-remaining": "not-a-number"})
    assert limiter.remaining is None


@pytest.mark.asyncio
async def test_github_rate_limiter_waits_when_near_exhausted() -> None:
    limiter = GitHubRateLimiter(min_remaining=1)
    reset_at = time.time() + 0.05
    limiter.update_from_headers({"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(reset_at)})

    start = time.monotonic()
    await limiter.wait_if_needed()
    elapsed = time.monotonic() - start

    assert elapsed >= 0.04  # waited roughly until reset, allowing scheduling slack
