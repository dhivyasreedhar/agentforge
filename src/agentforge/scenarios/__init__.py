"""Fault-injection harness and golden scenarios for the OTel Demo reference
application (Phase 5) — test infrastructure the investigation workflows run
against, not a tool adapter (see `integrations.otel_demo` for those). Builds
against `core.models.GoldenScenario`, a Phase 0 stub declared for exactly this
purpose and never implemented until now. This package only *builds and runs*
golden scenarios and records their experiment metadata — scoring/regression
tracking over time stays Phase 10's `EvaluationHarness`, per
`docs/ROADMAP.md`'s Phase 5/Phase 10 split.
"""
