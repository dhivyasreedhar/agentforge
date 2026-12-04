"""Fault-injection harness and golden scenarios for the OTel Demo reference
application — test infrastructure the investigation workflows run against, not
a tool adapter (see `integrations.otel_demo` for those). Builds against
`core.models.GoldenScenario`, a stub declared in the original design sketch for
exactly this purpose and never implemented until now. This package only
*builds and runs* golden scenarios and records their experiment metadata —
scoring/regression tracking over time stays the evaluation harness's job, per
`docs/ROADMAP.md`'s split between the reference application and the evaluation
harness.
"""
