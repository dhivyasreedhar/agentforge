"""Data ingestion: config-driven connectors + parsers that turn external sources
(local directories, git repositories, GitHub API resources) into normalized
`agentforge.core.models.Document` objects, with incremental sync, deduplication,
manifests, checkpoints, and structured reports. See docs/ROADMAP.md Phase 1 and
docs/DATA_SOURCES.md for the sources this ingests from.

No embeddings, no retrieval, no agent reasoning here — that starts Phase 3+.
"""
