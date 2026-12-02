"""Secret redaction for memory records, applied by `MemoryManager` to every record
before it ever reaches a `MemoryStore.write()` call — no kind-specific module is
trusted to redact its own content. Independently implemented (not imported) from
`tools.redaction`'s regex-based approach, since `memory` depends only on `core`, never
on `tools`' concrete module — the same "independently reimplement the same technique"
pattern `agents.grounding` already uses relative to `tools`' `$ref` convention.

`redact_metadata` (structured dict, key-pattern match) is the same technique
`tools.redaction.redact_arguments` uses. `redact_text` is new: memory records are
long-lived free text, exactly the kind of artifact where a leaked API key would be
worst to persist, so a best-effort regex scan over `content` catches a few common
secret *shapes* (OpenAI `sk-`, GitHub `ghp_`/`gho_`/`ghs_`, AWS `AKIA`, a generic
`Bearer <token>` header) — explicitly best-effort, not an exhaustive secret scanner.
"""

from __future__ import annotations

import re
from typing import Any

REDACTED = "[REDACTED]"

_SECRET_KEY_PATTERN = re.compile(
    r"(secret|password|passwd|token|api[_-]?key|authorization|credential|private[_-]?key)",
    re.IGNORECASE,
)

_SECRET_SHAPE_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"gh[pos]_[A-Za-z0-9]{20,}"),
    re.compile(r"AKIA[A-Z0-9]{16}"),
    re.compile(r"[Bb]earer\s+[A-Za-z0-9._-]{16,}"),
]


def redact_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Recursively redacts values whose key looks secret-shaped. Structure is
    preserved so the redacted record still shows *which* field was a secret, just
    not its value.
    """

    return {key: _redact_value(key, value) for key, value in metadata.items()}


def _redact_value(key: str, value: Any) -> Any:
    if _SECRET_KEY_PATTERN.search(key):
        return REDACTED
    if isinstance(value, dict):
        return redact_metadata(value)
    if isinstance(value, list):
        return [_redact_value(key, item) for item in value]
    return value


def redact_text(content: str) -> str:
    """Best-effort: replaces substrings matching a known secret *shape*. Does not
    catch every possible secret — only the shapes in `_SECRET_SHAPE_PATTERNS`.
    """

    redacted = content
    for pattern in _SECRET_SHAPE_PATTERNS:
        redacted = pattern.sub(REDACTED, redacted)
    return redacted
