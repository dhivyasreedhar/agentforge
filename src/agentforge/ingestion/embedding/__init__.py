"""Embedding provider abstraction, caching, and Qdrant indexing — the "embedders"
half of `ingestion`'s "loaders, chunkers, embedders" scope (see
docs/ARCHITECTURE.md Section 3). Query-time retrieval lives in `agentforge.retrieval`
instead; this package only turns chunks into vectors and puts them in the index.
"""
