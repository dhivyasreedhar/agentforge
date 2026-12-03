# Model Comparison: Real Results, Hardware, and Honesty Caveats

Every number in this document comes from actually running
`agentforge models compare --models llama3.2:3b` against a real local Ollama server on
the development machine this session (`docs/progress-log.md` has the full model
inference gateway entry). Reproduce with:

```bash
uv run agentforge models compare --models llama3.2:3b
```

Add `gpt-6.2-astra`/`claude-haiku-5-5` to `--models` once real `OPENAI_API_KEY`/
`ANTHROPIC_API_KEY` values are configured — neither was available this session, so
neither appears in the results below. See `docs/MODEL_PROVIDERS.md` for exactly what
was and wasn't verified for each provider.

## What was built

Five reproducible tasks (`configs/eval/model_comparison_tasks.yaml`), one per the four
named categories (two for instruction following), each scored **deterministically** —
exact match, comma count, tool-name match, JSON-Schema-validity + field match, or
substring match — never LLM-graded, the same convention as
`configs/eval/retrieval_queries.yaml`. `models/comparison.py::run_comparison_suite`
records, per (task, model): the real model_id, provider, pass/fail, real latency, real
token usage, real cost (zero here — no hosted price for a local model), and — because
this is a local model — real hardware and real throughput, not an invented "local
inference is free" assumption.

## Real results: `llama3.2:3b` via a local Ollama server

**Hardware** (real, `platform`/`sysctl`, not estimated): macOS 14.5, **Apple M3**,
arm64, reported alongside every local-model result row.

| Task | Category | Result | Latency | Prompt tok. | Completion tok. | Tok/s |
|---|---|---|---|---|---|---|
| instr01 | instruction_following | **PASS** | 0.846s | 37 | 3 | 3.5 |
| instr02 | instruction_following | **PASS** | 0.238s | 52 | 6 | 25.3 |
| tool01 | tool_selection | **PASS** | 0.553s | 212 | 19 | 34.3 |
| struct01 | structured_output | **PASS** | 0.417s | 41 | 14 | 33.6 |
| qa01 | grounded_qa | **PASS** | 0.190s | 90 | 7 | 36.8 |

5/5 passed. Cost is `$0.00` for every row — no hosted price is configured for a local
model (`configs/models/registry.yaml`'s `*_price_per_1k_tokens` are `null` for
`llama3.2:3b`); that is a statement about pricing configuration, not a claim that local
inference has no computational cost — the hardware/throughput columns above are exactly
how that real cost is reported instead.

**Throughput is noisy at this scale** (3.5–36.8 tok/s across five short calls on the
same machine, same model, same process) — the first call (instr01) was markedly slower
than the rest, consistent with a real, expected cold-start effect (model weights/KV
cache not yet warm in this process) rather than a bug; this is five calls, not a
throughput benchmark with enough repetitions to average that out.

## A real, non-obvious finding: tool-calling reliability was observed to be inconsistent across two different request shapes

While first exploring Ollama's OpenAI-compatible endpoint by hand (a raw HTTP request,
before any adapter code existed), a request **without an explicit `tool_choice` field**
caused `llama3.2:3b` to return malformed JSON *inside the `content` field* instead of a
proper `tool_calls` array — a real failure, not a fabricated one. Once the actual
adapter was implemented — which always sends an explicit `tool_choice: "auto"` (the
documented OpenAI default, made explicit rather than omitted) — the identical
tool-selection task (`tool01`) was run for real **4 separate times** (once in the
comparison suite above, three times in isolation while investigating the earlier
failure) and correctly produced a well-formed `tool_calls` array naming the right tool
every single time.

Both observations are reported because both are real: this specific 3B local model's
native tool-calling is good enough to pass a real test repeatedly when called the way
the shipped adapter calls it, but was observed to fail once under a slightly different,
less-explicit request shape. The honest conclusion is "reliability depends on exactly
how the request is built, more than larger/hosted models typically require" — not
"tool calling is broken" and not "tool calling is fully reliable." Ollama's own model
manifest advertises `tools` as a capability for `llama3.2:3b`; `configs/models/
registry.yaml` reflects that manifest claim (`supports_tool_calling: true`) while this
document is where the measured, more nuanced reliability picture actually lives.

## Limitations, reported honestly

- **Only one model was actually exercised live this session.** No `OPENAI_API_KEY`/
  `ANTHROPIC_API_KEY` was configured in this environment — `gpt-6.2-astra` and
  `claude-haiku-5-5` are real, implemented, unit-tested (mocked) adapters, not
  fabricated ones, but neither has a real comparison-task row here. Re-run the command
  above with real keys to get one.
- **Five tasks is not a statistically meaningful benchmark.** It's enough to exercise
  the mechanism (the Gateway, the scoring functions, the hardware/throughput reporting)
  for real and to surface one genuine, reportable finding (above) — not enough to make
  a general claim about this model's reliability across broader prompts.
- **Throughput wasn't isolated from cold-start effects.** The five calls ran back to
  back in one process; no attempt was made to separate a cold first call from a warmed
  steady state (c.f. the chunking/retrieval infrastructure's embedding-cache
  cold-vs-warm measurement, which *did* separate those — this comparison suite didn't
  need to for its purpose).
- **The `qa01` grounded-QA task's passage is itself a fact about this very project**
  (the loghub Linux log sample) — deliberately chosen so grounding could be verified
  by a human reading the passage, same reasoning as the retrieval eval set's
  human-verified `relevant_chunk_ids` (`docs/RETRIEVAL_ANALYSIS.md`), not because real
  external passages wouldn't work.
