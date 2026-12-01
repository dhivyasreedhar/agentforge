from __future__ import annotations

from agentforge.core.models import CompletionMessage
from agentforge.models.token_counting import estimate_message_tokens, estimate_tokens


def test_estimate_tokens_is_roughly_chars_over_four() -> None:
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcdefgh") == 2
    assert estimate_tokens("abcde") == 2  # rounds up


def test_estimate_message_tokens_adds_per_message_overhead() -> None:
    messages = [
        CompletionMessage(role="user", content="abcd"),  # 1 token + overhead
        CompletionMessage(role="assistant", content="abcd"),  # 1 token + overhead
    ]
    total = estimate_message_tokens(messages)
    assert total == (1 + 4) * 2


def test_estimate_message_tokens_of_empty_list_is_zero() -> None:
    assert estimate_message_tokens([]) == 0
