"""Embedding cache: a small sqlite3 database (stdlib, no new dependency) keyed by
`(content_hash, model_name)`, so re-embedding unchanged chunk content — on a
re-index, or when the same content appears in more than one chunk — is a cache
hit instead of a model call. Also what the context assembler's semantic-redundancy
check reads from, rather than re-embedding to compare similarity.
"""

from __future__ import annotations

import array
import sqlite3
from pathlib import Path


class EmbeddingCache:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS embeddings (
                content_hash TEXT NOT NULL,
                model_name TEXT NOT NULL,
                vector BLOB NOT NULL,
                PRIMARY KEY (content_hash, model_name)
            )
            """
        )
        self._conn.commit()

    def get(self, content_hash: str, model_name: str) -> list[float] | None:
        row = self._conn.execute(
            "SELECT vector FROM embeddings WHERE content_hash = ? AND model_name = ?",
            (content_hash, model_name),
        ).fetchone()
        if row is None:
            return None
        return array.array("f", row[0]).tolist()

    def get_many(self, content_hashes: list[str], model_name: str) -> dict[str, list[float]]:
        if not content_hashes:
            return {}
        placeholders = ",".join("?" for _ in content_hashes)
        rows = self._conn.execute(
            f"SELECT content_hash, vector FROM embeddings "
            f"WHERE model_name = ? AND content_hash IN ({placeholders})",
            (model_name, *content_hashes),
        ).fetchall()
        return {content_hash: array.array("f", blob).tolist() for content_hash, blob in rows}

    def put(self, content_hash: str, model_name: str, vector: list[float]) -> None:
        blob = array.array("f", vector).tobytes()
        self._conn.execute(
            "INSERT OR REPLACE INTO embeddings (content_hash, model_name, vector) VALUES (?, ?, ?)",
            (content_hash, model_name, blob),
        )
        self._conn.commit()

    def put_many(self, items: list[tuple[str, str, list[float]]]) -> None:
        if not items:
            return
        rows = [
            (content_hash, model_name, array.array("f", vector).tobytes())
            for content_hash, model_name, vector in items
        ]
        self._conn.executemany(
            "INSERT OR REPLACE INTO embeddings (content_hash, model_name, vector) VALUES (?, ?, ?)",
            rows,
        )
        self._conn.commit()

    def size(self) -> int:
        row = self._conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()
        return int(row[0])

    def close(self) -> None:
        self._conn.close()
