from __future__ import annotations

from pathlib import Path

from agentforge.ingestion.embedding.cache import EmbeddingCache


def test_get_on_empty_cache_returns_none(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.db")
    assert cache.get("missing-hash", "model-a") is None
    cache.close()


def test_put_then_get_round_trips(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.db")
    cache.put("h1", "model-a", [1.0, 2.0, 3.0])
    assert cache.get("h1", "model-a") == [1.0, 2.0, 3.0]
    cache.close()


def test_cache_is_keyed_by_both_hash_and_model(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.db")
    cache.put("h1", "model-a", [1.0])
    cache.put("h1", "model-b", [2.0])
    assert cache.get("h1", "model-a") == [1.0]
    assert cache.get("h1", "model-b") == [2.0]
    cache.close()


def test_put_overwrites_existing_entry(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.db")
    cache.put("h1", "model-a", [1.0])
    cache.put("h1", "model-a", [9.0])
    assert cache.get("h1", "model-a") == [9.0]
    cache.close()


def test_get_many_returns_only_found_entries(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.db")
    cache.put("h1", "model-a", [1.0])
    cache.put("h2", "model-a", [2.0])
    result = cache.get_many(["h1", "h2", "h3-missing"], "model-a")
    assert result == {"h1": [1.0], "h2": [2.0]}
    cache.close()


def test_get_many_with_empty_input_returns_empty_dict(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.db")
    assert cache.get_many([], "model-a") == {}
    cache.close()


def test_put_many_batches_inserts(tmp_path: Path) -> None:
    cache = EmbeddingCache(tmp_path / "cache.db")
    cache.put_many([("h1", "model-a", [1.0]), ("h2", "model-a", [2.0])])
    assert cache.size() == 2
    cache.close()


def test_cache_persists_across_reopen(tmp_path: Path) -> None:
    path = tmp_path / "cache.db"
    cache = EmbeddingCache(path)
    cache.put("h1", "model-a", [1.0, 2.0])
    cache.close()

    reopened = EmbeddingCache(path)
    assert reopened.get("h1", "model-a") == [1.0, 2.0]
    reopened.close()
