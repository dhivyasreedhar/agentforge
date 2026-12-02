"""Expiration policy. Default TTLs are deliberately asymmetric across kinds: a
`working`-memory scratch item is useless the moment its task ends; a `semantic` fact
earned real evidence to get written and stays valid until something actually
contradicts it, not on a clock. Callers may always set `MemoryRecord.expires_at`
explicitly to override a kind's default.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from agentforge.core.models import MemoryKind, MemoryRecord

DEFAULT_TTL_SECONDS: dict[MemoryKind, float | None] = {
    "working": 3600.0,
    "session": 30 * 24 * 3600.0,
    "episodic": None,
    "semantic": None,
    "procedural": None,
}


def default_expires_at(kind: MemoryKind, *, created_at: datetime) -> datetime | None:
    ttl = DEFAULT_TTL_SECONDS[kind]
    if ttl is None:
        return None
    return created_at + timedelta(seconds=ttl)


def is_expired(record: MemoryRecord, *, now: datetime) -> bool:
    if record.status in ("expired", "deleted"):
        return True
    return record.expires_at is not None and now >= record.expires_at
