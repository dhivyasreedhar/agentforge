"""The one shared Qdrant schema definition both indexing (this package) and
querying (`agentforge.retrieval`) agree on: collection name, named-vector names,
and point-id derivation. This is a deliberate, narrow exception to "subpackages
don't depend on each other directly" (ADR 0001): `retrieval` imports these
constants from here rather than each side guessing a matching schema
independently. It's infrastructure identity (both sides must mean the same
collection), not a swappable implementation detail — recorded as such rather than
silently crossing the layering rule.
"""

from __future__ import annotations

import uuid

from qdrant_client import AsyncQdrantClient, QdrantClient
from qdrant_client.models import Distance, SparseVectorParams, VectorParams

from agentforge.core.config import Settings
from agentforge.core.errors import ConfigurationError

COLLECTION_NAME = "agentforge_chunks"
DENSE_VECTOR_NAME = "dense"
SPARSE_VECTOR_NAME = "sparse"

_POINT_ID_NAMESPACE = uuid.UUID("5e3b8f1e-4b9a-4e8b-9c1a-1f7b3b9f5a01")


def point_id_for(chunk_id: str) -> str:
    """Qdrant point ids must be an unsigned int or a UUID — `chunk_id` (a hex
    string) isn't, so this derives a stable UUID5 from it. The original
    `chunk_id` is always also stored in the point's payload.
    """

    return str(uuid.uuid5(_POINT_ID_NAMESPACE, chunk_id))


def get_qdrant_client(settings: Settings, *, local_path: str | None = None) -> QdrantClient:
    """`local_path` (an embedded, on-disk/in-memory Qdrant — no server) is for
    tests; a real run connects to `settings.qdrant_url` (the docker-compose
    service, or any real Qdrant endpoint).
    """

    if local_path is not None:
        return QdrantClient(path=local_path)
    if settings.qdrant_url is not None:
        return QdrantClient(url=str(settings.qdrant_url))
    raise ConfigurationError(
        "no Qdrant connection configured: set QDRANT_URL or pass local_path (tests only)"
    )


def get_async_qdrant_client(
    settings: Settings, *, local_path: str | None = None
) -> AsyncQdrantClient:
    """Async counterpart of `get_qdrant_client`, used by `agentforge.retrieval`
    (query-time code is async-first; indexing is a batch CLI operation and uses
    the sync client instead).
    """

    if local_path is not None:
        return AsyncQdrantClient(path=local_path)
    if settings.qdrant_url is not None:
        return AsyncQdrantClient(url=str(settings.qdrant_url))
    raise ConfigurationError(
        "no Qdrant connection configured: set QDRANT_URL or pass local_path (tests only)"
    )


def ensure_collection(client: QdrantClient, *, dense_dim: int, recreate: bool = False) -> None:
    exists = client.collection_exists(COLLECTION_NAME)
    if exists and recreate:
        client.delete_collection(COLLECTION_NAME)
        exists = False
    if exists:
        return
    client.create_collection(
        collection_name=COLLECTION_NAME,
        vectors_config={DENSE_VECTOR_NAME: VectorParams(size=dense_dim, distance=Distance.COSINE)},
        sparse_vectors_config={SPARSE_VECTOR_NAME: SparseVectorParams()},
    )


async def ensure_collection_async(
    client: AsyncQdrantClient, *, dense_dim: int, recreate: bool = False
) -> None:
    exists = await client.collection_exists(COLLECTION_NAME)
    if exists and recreate:
        await client.delete_collection(COLLECTION_NAME)
        exists = False
    if exists:
        return
    await client.create_collection(
        collection_name=COLLECTION_NAME,
        vectors_config={DENSE_VECTOR_NAME: VectorParams(size=dense_dim, distance=Distance.COSINE)},
        sparse_vectors_config={SPARSE_VECTOR_NAME: SparseVectorParams()},
    )
