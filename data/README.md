# data/

Local data: ingested fixtures, chunked/embedded output, and OTel Demo fault-injection
experiment logs (`data/incidents/experiments.jsonl` — see `docs/OTEL_DEMO.md`) —
populated starting Phase 1 (ingestion) and Phase 5 (fault-injection scenarios). Phase
10's evaluation harness scores/regression-tracks against the same golden scenarios,
not a separate data source. Contents are gitignored (see `.gitignore`); only this file
and `.gitkeep` are tracked.
