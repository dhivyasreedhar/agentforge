"""Batch, incremental embedding + Qdrant indexing.

**Design note on what "incremental" means here, fixed after a real bug found
while testing this phase**: the first version of this indexer skipped the
Qdrant *upsert* itself for any chunk the on-disk manifest already marked as
unchanged. That's only correct if the manifest and the Qdrant store it refers
to are always the same pair — point it at a *different* (or freshly recreated)
Qdrant store while reusing an old manifest, and those "unchanged" chunks would
be silently missing from the new store, since they were never actually
upserted into it. Caught by actually testing against a fresh local store with
an old manifest (not assumed correct from the happy-path test alone).

Fixed by decoupling the two concerns: every discovered chunk is **always**
upserted (cheap and idempotent — the `point_id_for` derivation is deterministic,
so upserting the same chunk twice just overwrites the same point). Only the
*expensive* dense embedding call is skipped on a cache hit, via
`EmbeddingCache` keyed by `(content_hash, model_name)` — correct regardless of
which Qdrant store is being written to, since the cache has no Qdrant-store
identity baked into it. The on-disk manifest is kept for its own real
value — a `chunks_skipped_unchanged` reporting stat and an audit trail of
what's been seen — but no longer gates correctness.

A second, related gap found the same way: two chunks with byte-identical
content *within the same batch* (duplicate content across documents is real —
see `docs/RETRIEVAL_ANALYSIS.md`) both missed the persisted cache on its first
lookup (neither was in it yet), so each triggered its own real embed call
instead of the second reusing the first's in-flight result. Fixed by
deduplicating by `content_hash` before embedding within a batch, not just
across batches/runs via the persisted cache.
"""

from __future__ import annotations

import resource
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct
from qdrant_client.models import SparseVector as QdrantSparseVector

from agentforge.core.models import Chunk
from agentforge.ingestion.embedding.cache import EmbeddingCache
from agentforge.ingestion.embedding.manifest import IndexManifest, IndexManifestEntry, IndexVersion
from agentforge.ingestion.embedding.providers import DenseEmbeddingProvider, SparseEmbeddingProvider
from agentforge.ingestion.embedding.qdrant_schema import (
    COLLECTION_NAME,
    DENSE_VECTOR_NAME,
    SPARSE_VECTOR_NAME,
    ensure_collection,
    point_id_for,
)
from agentforge.ingestion.embedding.report import IndexingReport

_BATCH_SIZE = 32


def _peak_memory_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / (1024 * 1024) if sys.platform == "darwin" else peak / 1024


class Indexer:
    def __init__(
        self,
        *,
        client: QdrantClient,
        dense_provider: DenseEmbeddingProvider,
        sparse_provider: SparseEmbeddingProvider,
        cache: EmbeddingCache,
        index_dir: Path,
        batch_size: int = _BATCH_SIZE,
    ) -> None:
        self._client = client
        self._dense = dense_provider
        self._sparse = sparse_provider
        self._cache = cache
        self._index_dir = index_dir
        self._batch_size = batch_size
        self._manifest_path = index_dir / "manifest.json"
        self._version_path = index_dir / "version.json"

    async def index(self, chunks_with_strategy: list[tuple[Chunk, str]]) -> IndexingReport:
        started = time.monotonic()
        started_at = datetime.now(UTC)
        errors: list[str] = []

        ensure_collection(self._client, dense_dim=self._dense.dimensions)

        current_version = IndexVersion(
            dense_model=self._dense.model_name,
            dense_dimensions=self._dense.dimensions,
            sparse_model=self._sparse.model_name,
            chunking_strategies_included=sorted({s for _, s in chunks_with_strategy}),
            created_at=started_at,
        )
        previous_version = IndexVersion.load(self._version_path)
        if previous_version is not None and not previous_version.is_compatible_with(
            current_version
        ):
            errors.append(
                f"index version mismatch: previous index used "
                f"dense={previous_version.dense_model}/sparse={previous_version.sparse_model}, "
                f"this run uses dense={current_version.dense_model}/"
                f"sparse={current_version.sparse_model} — a full re-index is required; "
                f"continuing to upsert anyway, but old vectors from the previous model are "
                f"now incompatible with these and should be purged"
            )

        manifest = IndexManifest.load(self._manifest_path)
        skipped_unchanged = sum(
            1
            for chunk, _ in chunks_with_strategy
            if manifest.is_unchanged(chunk.chunk_id, chunk.metadata.content_hash)
        )

        cache_hits = 0
        cache_misses = 0
        upserted = 0

        for batch_start in range(0, len(chunks_with_strategy), self._batch_size):
            batch = chunks_with_strategy[batch_start : batch_start + self._batch_size]
            texts = [chunk.content for chunk, _ in batch]
            hashes = [chunk.metadata.content_hash for chunk, _ in batch]

            cached = self._cache.get_many(hashes, self._dense.model_name)

            # Dedup by hash before embedding: two chunks with byte-identical
            # content (duplicate content across documents, or a chunk that
            # legitimately repeats elsewhere) in the same batch must only
            # trigger one real embed call, not one per chunk — found as a
            # real gap while testing this phase (the persisted cache alone
            # only helps across *runs*, not within one batch's first pass).
            text_by_missing_hash: dict[str, str] = {}
            for i, h in enumerate(hashes):
                if h not in cached and h not in text_by_missing_hash:
                    text_by_missing_hash[h] = texts[i]

            if text_by_missing_hash:
                missing_hashes = list(text_by_missing_hash)
                new_vectors = await self._dense.embed_documents(
                    [text_by_missing_hash[h] for h in missing_hashes]
                )
                self._cache.put_many(
                    [
                        (h, self._dense.model_name, vector)
                        for h, vector in zip(missing_hashes, new_vectors, strict=True)
                    ]
                )
                for h, vector in zip(missing_hashes, new_vectors, strict=True):
                    cached[h] = vector

            cache_misses += len(text_by_missing_hash)
            cache_hits += len(hashes) - len(text_by_missing_hash)

            dense_vectors = [cached[h] for h in hashes]
            sparse_vectors = await self._sparse.embed_documents(texts)

            points = [
                PointStruct(
                    id=point_id_for(chunk.chunk_id),
                    vector={
                        DENSE_VECTOR_NAME: dense_vectors[i],
                        SPARSE_VECTOR_NAME: QdrantSparseVector(
                            indices=sparse_vectors[i].indices, values=sparse_vectors[i].values
                        ),
                    },
                    payload={
                        "chunk_id": chunk.chunk_id,
                        "document_id": chunk.metadata.parent_document_id,
                        "content": chunk.content,
                        "source_location": chunk.metadata.source_location,
                        "source_revision": chunk.metadata.source_revision,
                        "document_type": chunk.metadata.document_type,
                        "heading_context": chunk.metadata.heading_context,
                        "chunking_strategy": strategy,
                        "parent_chunk_id": chunk.metadata.parent_chunk_id,
                    },
                )
                for i, (chunk, strategy) in enumerate(batch)
            ]
            self._client.upsert(collection_name=COLLECTION_NAME, points=points)
            upserted += len(points)

            now = datetime.now(UTC)
            for chunk, _ in batch:
                manifest.update(
                    IndexManifestEntry(
                        chunk_id=chunk.chunk_id,
                        content_hash=chunk.metadata.content_hash,
                        indexed_at=now,
                    )
                )

        manifest.save(self._manifest_path)
        current_version.save(self._version_path)

        finished_at = datetime.now(UTC)
        return IndexingReport(
            started_at_iso=started_at.isoformat(),
            finished_at_iso=finished_at.isoformat(),
            duration_seconds=time.monotonic() - started,
            chunks_discovered=len(chunks_with_strategy),
            chunks_embedded=cache_misses,
            chunks_skipped_unchanged=skipped_unchanged,
            chunks_upserted=upserted,
            embedding_cache_hits=cache_hits,
            embedding_cache_misses=cache_misses,
            peak_memory_mb=round(_peak_memory_mb(), 1),
            errors=errors,
        )
