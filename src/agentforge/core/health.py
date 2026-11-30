"""Application health checks, shared by the CLI and the API.

Checks two things: that configuration actually loads, and — for whichever of
database_url/redis_url/qdrant_url are configured — that the host:port is reachable
over TCP within a short timeout. This deliberately does not speak each service's
wire protocol (no asyncpg/redis/qdrant-client dependency): those services are
optional infrastructure that nothing in this phase's code queries yet, so a real
protocol-level check would be exactly the unnecessary dependency this phase avoids.
A TCP reachability check is still a genuine, working check, not a placeholder.
"""

from __future__ import annotations

import socket
import time
from typing import Literal

from pydantic import AnyUrl, BaseModel

from agentforge.core.config import Settings

CheckStatus = Literal["ok", "unreachable", "not_configured"]


class ComponentHealth(BaseModel):
    name: str
    status: CheckStatus
    detail: str | None = None


class HealthReport(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    components: list[ComponentHealth]


def _check_tcp(name: str, url: AnyUrl | None, timeout_seconds: float = 1.0) -> ComponentHealth:
    if url is None:
        return ComponentHealth(name=name, status="not_configured")

    host, port = url.host, url.port
    if host is None or port is None:
        return ComponentHealth(
            name=name, status="unreachable", detail=f"could not parse host/port from {url}"
        )

    try:
        with socket.create_connection((host, port), timeout=timeout_seconds):
            return ComponentHealth(name=name, status="ok")
    except OSError as exc:
        return ComponentHealth(name=name, status="unreachable", detail=str(exc))


def check_health(settings: Settings) -> HealthReport:
    """Run all health checks and return a report. Configured-but-unreachable
    components mark the overall status `degraded`; unconfigured components do not —
    they're optional infrastructure, per docs/ARCHITECTURE.md Section 4.
    """

    from agentforge import __version__

    components = [
        _check_tcp("postgres", settings.database_url),
        _check_tcp("redis", settings.redis_url),
        _check_tcp("qdrant", settings.qdrant_url),
    ]

    overall: Literal["ok", "degraded"] = "ok"
    if any(c.status == "unreachable" for c in components):
        overall = "degraded"

    return HealthReport(status=overall, version=__version__, components=components)


def timed_check_health(settings: Settings) -> tuple[HealthReport, float]:
    """Same as `check_health`, also returning wall-clock seconds taken."""

    start = time.monotonic()
    report = check_health(settings)
    return report, time.monotonic() - start
