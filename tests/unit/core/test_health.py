from __future__ import annotations

import socket
import threading
from collections.abc import Iterator

import pytest

from agentforge.core.config import Settings
from agentforge.core.health import check_health, timed_check_health


@pytest.fixture
def listening_port() -> Iterator[int]:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    stop = threading.Event()

    def accept_loop() -> None:
        server.settimeout(0.1)
        while not stop.is_set():
            try:
                conn, _ = server.accept()
                conn.close()
            except TimeoutError:
                continue

    thread = threading.Thread(target=accept_loop, daemon=True)
    thread.start()
    try:
        yield port
    finally:
        stop.set()
        thread.join(timeout=1)
        server.close()


def test_health_ok_when_nothing_configured(unset_infra_env: None) -> None:
    settings = Settings(_env_file=None)
    report = check_health(settings)
    assert report.status == "ok"
    assert all(c.status == "not_configured" for c in report.components)


def test_health_ok_when_configured_service_reachable(listening_port: int) -> None:
    settings = Settings(_env_file=None, database_url=f"postgresql://localhost:{listening_port}/db")
    report = check_health(settings)
    postgres = next(c for c in report.components if c.name == "postgres")
    assert postgres.status == "ok"
    assert report.status == "ok"


def test_health_degraded_when_configured_service_unreachable() -> None:
    settings = Settings(_env_file=None, database_url="postgresql://localhost:1/db")
    report = check_health(settings)
    postgres = next(c for c in report.components if c.name == "postgres")
    assert postgres.status == "unreachable"
    assert report.status == "degraded"


def test_timed_check_health_reports_a_duration(unset_infra_env: None) -> None:
    settings = Settings(_env_file=None)
    _report, seconds = timed_check_health(settings)
    assert seconds >= 0
