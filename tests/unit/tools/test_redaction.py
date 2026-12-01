from __future__ import annotations

from agentforge.tools.redaction import REDACTED, redact_arguments


def test_redacts_top_level_secret_shaped_keys() -> None:
    result = redact_arguments({"github_token": "ghp_real_secret", "owner": "octocat"})
    assert result["github_token"] == REDACTED
    assert result["owner"] == "octocat"


def test_case_insensitive_and_matches_common_credential_names() -> None:
    result = redact_arguments(
        {"API_KEY": "x", "Password": "y", "Authorization": "z", "private_key": "w", "q": "safe"}
    )
    assert result["API_KEY"] == REDACTED
    assert result["Password"] == REDACTED
    assert result["Authorization"] == REDACTED
    assert result["private_key"] == REDACTED
    assert result["q"] == "safe"


def test_redacts_nested_dicts_and_lists_preserving_structure() -> None:
    result = redact_arguments(
        {
            "headers": {"authorization": "secret-value", "accept": "application/json"},
            "items": [{"password": "s1"}, {"password": "s2"}],
        }
    )
    assert result["headers"]["authorization"] == REDACTED
    assert result["headers"]["accept"] == "application/json"
    assert result["items"][0]["password"] == REDACTED
    assert result["items"][1]["password"] == REDACTED


def test_does_not_redact_non_secret_keys() -> None:
    result = redact_arguments({"query": "select * from logs", "limit": 10})
    assert result == {"query": "select * from logs", "limit": 10}
