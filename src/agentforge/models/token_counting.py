"""A deliberately crude token-count *estimate*, used only for the Model Gateway's
pre-flight context-window guard (`gateway.py`) — never for billing. Real usage/cost
always comes from the provider's own reported `TokenUsage` after a call completes.

A uniform chars/4 heuristic, not a per-provider tokenizer: exact BPE tokenization
differs by provider and by model family, and getting it exactly right buys nothing
here — the guard only needs to catch an obviously-oversized request before paying for
a network round trip to find out the hard way. `ingestion.chunking.tokenizer`'s real,
vendored `cl100k_base` encoding stays scoped to chunking, which is where exact counts
actually matter (chunk sizing); reusing it here would be cross-package coupling for a
rough estimate that doesn't need it.
"""

from __future__ import annotations

import math

from agentforge.core.models import CompletionMessage

_CHARS_PER_TOKEN_ESTIMATE = 4


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return math.ceil(len(text) / _CHARS_PER_TOKEN_ESTIMATE)


def estimate_message_tokens(messages: list[CompletionMessage]) -> int:
    """A per-message overhead of a few tokens is added per message (role/formatting
    tokens every real wire format adds) — still a deliberately rough estimate, not a
    claim of exactness.
    """

    per_message_overhead = 4
    return sum(estimate_tokens(message.content) + per_message_overhead for message in messages)
