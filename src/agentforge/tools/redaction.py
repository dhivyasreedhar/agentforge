"""Secret redaction. Applied centrally by the executor to every argument dict before
it is ever written to a `ToolExecutionTrace` or logged — no adapter or integration is
trusted to redact its own arguments.
"""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"

_SECRET_KEY_PATTERN = re.compile(
    r"(secret|password|passwd|token|api[_-]?key|authorization|credential|private[_-]?key)",
    re.IGNORECASE,
)


def redact_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
    """Recursively redacts values whose key looks secret-shaped (case-insensitive
    substring match against common credential names). Structure is preserved so the
    redacted trace still shows *which* argument was a secret, just not its value.
    """

    return {key: _redact_value(key, value) for key, value in arguments.items()}


def _redact_value(key: str, value: Any) -> Any:
    if _SECRET_KEY_PATTERN.search(key):
        return REDACTED
    if isinstance(value, dict):
        return redact_arguments(value)
    if isinstance(value, list):
        return [_redact_value(key, item) for item in value]
    return value
