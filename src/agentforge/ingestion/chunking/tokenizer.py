"""Token counting for chunking. Uses `tiktoken`'s `cl100k_base` encoding (the same
BPE vocabulary used by GPT-3.5/4), loaded from a **vendored local file**
(`data/cl100k_base.tiktoken`, sha256 `223921b7...a7` — verified to match tiktoken's
own `expected_hash` for this encoding) rather than via `tiktoken.get_encoding()`,
which downloads the vocabulary from a CDN on first use.

This matters beyond convenience: the Phase 4 requirement is a sample corpus that
tests and CI can chunk "without depending on external network access." Token
counting is called on every single chunk, so if it silently needed a network
fetch, that requirement would be violated by the tokenizer, not just by the
corpus. Vendoring the ~1.6MB vocabulary file means token counting — and therefore
every chunking strategy — needs zero network access, ever, not just in tests.

`cl100k_base` is a reasonable, widely-used proxy for "a token" in a model-agnostic
project — it is not claimed to be the exact tokenizer of every provider; it is
documented here as the one concrete choice this subsystem makes, so counts are
real and reproducible rather than an unlabeled approximation.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import tiktoken
from tiktoken.load import load_tiktoken_bpe

_BPE_PATH = Path(__file__).parent / "data" / "cl100k_base.tiktoken"
_EXPECTED_SHA256 = "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"

_SPECIAL_TOKENS = {
    "<|endoftext|>": 100257,
    "<|fim_prefix|>": 100258,
    "<|fim_middle|>": 100259,
    "<|fim_suffix|>": 100260,
    "<|endofprompt|>": 100276,
}
_PAT_STR = (
    r"'(?i:[sdmt]|ll|ve|re)|[^\r\n\p{L}\p{N}]?+\p{L}++|\p{N}{1,3}+"
    r"| ?[^\s\p{L}\p{N}]++[\r\n]*+|\s++$|\s*[\r\n]|\s+(?!\S)|\s"
)


@lru_cache(maxsize=1)
def get_encoding() -> tiktoken.Encoding:
    """The `cl100k_base` encoding, built from the vendored local file. Cached —
    loading the BPE ranks is the expensive part, done once per process.
    """

    mergeable_ranks = load_tiktoken_bpe(str(_BPE_PATH), expected_hash=_EXPECTED_SHA256)
    return tiktoken.Encoding(
        name="cl100k_base",
        pat_str=_PAT_STR,
        mergeable_ranks=mergeable_ranks,
        special_tokens=_SPECIAL_TOKENS,
    )


def count_tokens(text: str) -> int:
    if not text:
        return 0
    return len(get_encoding().encode(text, disallowed_special=()))


def encode(text: str) -> list[int]:
    return get_encoding().encode(text, disallowed_special=())


def decode(tokens: list[int]) -> str:
    return get_encoding().decode(tokens)
