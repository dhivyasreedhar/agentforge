"""Structured logging configuration. One call, `configure_logging()`, wires stdlib
`logging` through `structlog` so every log line is a structured (JSON in non-local
envs, console-rendered locally) event — this is real, working configuration, not a
placeholder: anything in the codebase can call `get_logger(__name__)` today and get
usable structured output.
"""

from __future__ import annotations

import logging
import sys
from typing import cast

import structlog

from agentforge.core.config import Settings


def configure_logging(settings: Settings) -> None:
    """Configure stdlib logging + structlog. Idempotent — safe to call more than
    once (e.g. once at CLI startup, once at API startup in the same process).
    """

    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
    )

    # httpx (and httpcore underneath it) log every request at INFO, which otherwise
    # propagates to the root handler above and interleaves with any CLI command's own
    # stdout JSON output — a real rough edge first flagged in docs/RETRIEVAL_ANALYSIS.md
    # and hit again in the model inference gateway, where it actually broke piped JSON
    # parsing for `agentforge models compare`. Quieted here, once, for every command
    # rather than patched per call site.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    shared_processors: list[structlog.typing.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.stdlib.ExtraAdder(),
    ]

    renderer: structlog.typing.Processor
    if settings.app_env in ("local", "test"):
        renderer = structlog.dev.ConsoleRenderer()
    else:
        renderer = structlog.processors.JSONRenderer()

    structlog.configure(
        processors=[*shared_processors, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, renderer],
    )
    root_handler = logging.getLogger().handlers[0]
    root_handler.setFormatter(formatter)


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a structured logger bound to `name` (conventionally `__name__`)."""

    return cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))
