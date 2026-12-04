"""Reconstructs a human-readable timeline from a completed (or in-progress) task's
stored `ExecutionEvent` log alone — `CheckpointStore.list_events`, part of the
agent engine's own checkpointing. Deliberately a pure function over data already
durably persisted:
replay must work identically whether or not Redis/live streaming was ever involved,
proving the event log (not the live stream) is the actual source of truth.
"""

from __future__ import annotations

from agentforge.core.models import ExecutionEvent


def build_timeline(events: list[ExecutionEvent]) -> list[str]:
    ordered = sorted(events, key=lambda e: e.occurred_at)
    lines = []
    for event in ordered:
        timestamp = event.occurred_at.isoformat()
        step = f" [{event.step_id}]" if event.step_id else ""
        lines.append(f"{timestamp} {event.event_type}{step}: {event.summary}")
    return lines
