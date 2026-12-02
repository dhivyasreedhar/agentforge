from __future__ import annotations

from agentforge.memory.redaction import REDACTED, redact_metadata, redact_text


def test_redact_metadata_redacts_secret_shaped_keys() -> None:
    redacted = redact_metadata({"api_key": "sk-abc123", "name": "cartservice"})
    assert redacted["api_key"] == REDACTED
    assert redacted["name"] == "cartservice"


def test_redact_metadata_is_recursive_through_nested_dicts_and_lists() -> None:
    redacted = redact_metadata({"outer": {"password": "hunter2"}, "entries": [{"token": "abc"}]})
    assert redacted["outer"]["password"] == REDACTED
    assert redacted["entries"][0]["token"] == REDACTED


def test_redact_text_replaces_openai_shaped_key() -> None:
    text = "the key is sk-" + "a" * 32 + " please use it"
    redacted = redact_text(text)
    assert "sk-" not in redacted
    assert REDACTED in redacted


def test_redact_text_replaces_github_token() -> None:
    text = "token: ghp_" + "b" * 36
    assert redact_text(text) == f"token: {REDACTED}"


def test_redact_text_replaces_aws_key() -> None:
    text = "AKIA1234567890ABCDEF is the access key"
    assert REDACTED in redact_text(text)


def test_redact_text_replaces_bearer_token() -> None:
    text = "Authorization: Bearer abcdefghijklmnop0123456789"
    assert "Bearer" not in redact_text(text) or REDACTED in redact_text(text)


def test_redact_text_leaves_ordinary_text_untouched() -> None:
    text = "cartservice is flaky under load"
    assert redact_text(text) == text
