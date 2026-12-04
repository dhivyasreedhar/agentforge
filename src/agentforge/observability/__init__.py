"""Structured execution events, real-time streaming, self-instrumentation via
OpenTelemetry. Durable event persistence lives alongside the agent engine's own
checkpointing (`agents.checkpoint`); this package adds the live-streaming
(`redis_bus.py`) and replay (`replay.py`) layers on top of that same event log.
"""
