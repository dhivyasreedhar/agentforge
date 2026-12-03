# data/

Local data: ingested fixtures, chunked/embedded output, and OTel Demo fault-injection
experiment logs (`data/incidents/experiments.jsonl` — see `docs/OTEL_DEMO.md`) —
populated by the ingestion pipeline and by the OTel Demo reference application's
fault-injection scenarios. The evaluation harness scores/regression-tracks against
the same golden scenarios, not a separate data source. Contents are gitignored (see
`.gitignore`); only this file and `.gitkeep` are tracked.
