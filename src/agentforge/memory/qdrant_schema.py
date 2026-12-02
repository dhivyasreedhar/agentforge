"""`memory`'s own Qdrant collection (`agentforge_memory`) — a separate identity from
`ingestion.embedding.qdrant_schema`'s `agentforge_chunks` collection, independently
defined here rather than imported, since the two collections are different schema
identities (chunk embeddings vs. memory-record embeddings), not a shared one. This
mirrors `ingestion.embedding.qdrant_schema`'s pattern rather than extending its
exception — the one thing genuinely reused from there is the plain, generic
`get_qdrant_client`/`get_async_qdrant_client` client-builder functions (no schema
identity attached to those), the same functions `agentforge.retrieval` already reuses.
"""

from __future__ import annotations

import uuid

from qdrant_client import AsyncQdrantClient, QdrantClient
from qdrant_client.models import Distance, VectorParams

COLLECTION_NAME = "agentforge_memory"
DENSE_VECTOR_NAME = "dense"

_POINT_ID_NAMESPACE = uuid.UUID("8f2a4c6e-1d3b-4a5c-9e7f-2b6d8a1c4e9f")


def point_id_for(record_id: str) -> str:
    """Qdrant point ids must be an unsigned int or a UUID — `record_id` isn't, so
    this derives a stable UUID5 from it. The original `record_id` is always also
    stored in the point's payload.
    """

    return str(uuid.uuid5(_POINT_ID_NAMESPACE, record_id))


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
    )
