from __future__ import annotations

from agentforge.ingestion.chunking.tokenizer import count_tokens, decode, encode, get_encoding


def test_count_tokens_empty_string_is_zero() -> None:
    assert count_tokens("") == 0


def test_count_tokens_known_value() -> None:
    # verified once against the real tiktoken cl100k_base encoding
    assert count_tokens("hello world") == 2


def test_encode_decode_roundtrip() -> None:
    text = "The quick brown fox jumps over the lazy dog. 123 #hashtag!"
    assert decode(encode(text)) == text


def test_encoding_is_vendored_locally_not_downloaded() -> None:
    """Regression guard for the no-network requirement: the encoding must
    load from the vendored local file, never a URL.
    """

    from agentforge.ingestion.chunking.tokenizer import _BPE_PATH

    assert _BPE_PATH.exists()
    assert "://" not in str(_BPE_PATH)


def test_get_encoding_is_cached() -> None:
    assert get_encoding() is get_encoding()


def test_handles_text_resembling_special_tokens_without_raising() -> None:
    # disallowed_special=() means this must not raise, unlike tiktoken's default
    count_tokens("here is <|endoftext|> as literal text")
