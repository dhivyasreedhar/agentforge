# Model Inference Gateway

Built in Phase 3 (see `docs/ROADMAP.md`). A provider-independent `ModelProvider`
interface, real adapters for OpenAI, Anthropic, and local/OpenAI-compatible servers,
a config-driven capability registry, cost accounting, and a `ModelGateway` that adds
retries/timeouts/rate-limit handling/caching/routing on top of any adapter. This
document covers how to add a new provider, and the honesty caveats around what was and
wasn't verified live this session.

There is no agent-orchestration loop yet (that starts at Phase 4, not started). This
document describes the forward-compatible contract that orchestration will consume
once it exists — it does not claim orchestration exists today.

## Package layout

```
src/agentforge/models/
├── config.py                 # ModelRegistryConfig — loads configs/models/registry.yaml
├── capability_registry.py    # ModelCapabilityRegistry: .get(model_id), .get_route(name)
├── pricing.py                 # cost_for(usage, capabilities) — the only cost computation
├── token_counting.py          # a deliberately crude estimate, pre-flight guard only
├── caching.py                  # ResponseCache protocol + InMemoryResponseCache
├── router.py                   # apply_routing() — the simple, non-adaptive fallback baseline
├── gateway.py                   # ModelGateway — the one smart layer (see below)
├── comparison.py                 # reproducible model-comparison tasks
└── providers/
    ├── _openai_wire.py          # shared translation/transport for the OpenAI wire format
    ├── openai.py                 # OpenAIProvider
    ├── local_openai_compatible.py  # LocalOpenAICompatibleProvider (Ollama, etc.)
    └── anthropic.py               # AnthropicProvider (its own wire format)
```

## Adding a new provider, without touching `ModelGateway`

`ModelGateway` only ever calls three methods on anything it's handed — it has no
knowledge of OpenAI, Anthropic, or any other specific API. Adding a provider is two
steps:

**1. Implement the `ModelProvider` Protocol** (`agentforge.core.protocols.ModelProvider`):

```python
class MyProvider:
    provider_name = "my_provider"

    async def complete(self, request: CompletionRequest) -> CompletionResponse: ...

    def stream(self, request: CompletionRequest) -> AsyncIterator[CompletionChunk]:
        # an async-generator function (uses `yield`) — not declared `async def` in the
        # Protocol itself; see core/protocols.py's comment on why
        ...

    async def capabilities(self, model_id: str) -> ModelCapabilities: ...
```

No base class to inherit — matching the shape is enough (`ADR 0001`'s structural-typing
decision, validated for real here exactly as it was for `Tool` in Phase 2). A bare
adapter's `cost` field on its `CompletionResponse` should be a zero placeholder
(`CostEstimate(amount_usd=Decimal(0), model_id=...)`) — pricing is the Gateway's job,
not the adapter's (see Pricing below).

**2. Add a capability-registry entry** in `configs/models/registry.yaml` under your
provider's name, and register an instance of your class in the `providers` dict passed
to `ModelGateway(providers, registry)` (see `cli.py::_build_model_gateway` for the
pattern — three providers, one dict, one Gateway).

That's the entire integration surface. `gateway.py` has no knowledge of `MyProvider` —
it only ever calls `registered_provider.complete(request)`/`.stream(request)`/
`.capabilities(model_id)`, dispatched by looking up `capabilities.provider_name` in the
registry.

## CLI

```bash
uv run agentforge models list                                   # every registered model
uv run agentforge models inspect llama3.2:3b                     # one model's capabilities
uv run agentforge models run llama3.2:3b "hello" --max-tokens 20
uv run agentforge models run llama3.2:3b "count to 5" --stream
uv run agentforge models compare --models llama3.2:3b             # the comparison suite
```

## Model identifiers and pricing are configuration, never code

No `model_id` or price appears in any adapter — `configs/models/registry.yaml` is the
single source of truth, loaded by `ModelCapabilityRegistry`. The OpenAI/Anthropic
`model_id`s shipped in that file (`gpt-6.2-astra`, `claude-haiku-5-5`) are illustrative
examples pulled directly from each provider's own current docs at implementation time
(fetched live — see `docs/progress-log.md`), not invented and not promised to remain
"the latest" — provider catalogs change; edit the YAML, not the code, to track what
your account actually has.

## Pricing and cost ownership

Every real adapter (`openai.py`, `anthropic.py`, `local_openai_compatible.py`) returns
`cost=CostEstimate(amount_usd=Decimal(0), ...)` — a placeholder. `ModelGateway.complete()`
always overwrites it with `pricing.cost_for(response.usage, capabilities)`, computed
from the registry's configurable `input_price_per_1k_tokens`/`output_price_per_1k_tokens`
and the adapter's real (never estimated) `TokenUsage`. **Calling a bare adapter directly
bypasses cost accounting** — go through `ModelGateway` for a real cost figure.

A local model's `*_price_per_1k_tokens` fields are `null` — there's no per-token hosted
price for local inference. Its real cost is hardware + throughput, reported in
`docs/MODEL_COMPARISON.md`, not an invented dollar figure.

## Context-window checks

`token_counting.estimate_tokens()` is a deliberately crude chars/4 heuristic, documented
as an estimate — not a per-provider tokenizer. It is used only for `ModelGateway`'s
pre-flight guard (reject an obviously-oversized request before paying for a round trip);
real usage accounting always comes from the provider's own reported numbers after a
call, never from this estimate.

## Retries, timeouts, and rate limits

`ModelGateway` wraps every `complete()` call in `asyncio.wait_for` (timeout) and retries
on `TimeoutError`/`RateLimitError` up to `GatewayConfig.max_retries` times, with
exponential backoff + jitter — honoring `RateLimitError.retry_after_seconds` exactly
when a provider reports one (same pattern as `ConnectorRateLimitError`/
`ToolRateLimitError` elsewhere in this codebase). `stream()` is not retried — a stream
that fails partway raises; re-issuing a fresh request is the caller's job, since safely
resuming a partial stream isn't a well-defined operation across providers.

## Routing — a simple, configurable baseline, not the adaptive research router

`configs/models/registry.yaml`'s `routes` section defines named, ordered fallback
chains (`RoutingPolicy`). `ModelGateway.complete_with_routing(request, route=...)` tries
each `model_id` in order, returning the first success or raising
`AllRoutesExhaustedError`. This is explicitly the fixed-policy baseline, not Phase 11's
adaptive, learned router — the request was explicit that the adaptive router is out of
scope for this phase.

## Streaming and tool calls — a documented gap

A real local server (Ollama) was verified to stream tool-call *arguments* as raw string
fragments spread across many chunks, not one JSON object per chunk. Accumulating a
well-formed `ModelToolCall` mid-stream would need fragile partial-JSON parsing, so this
phase doesn't attempt it: `CompletionChunk.tool_call_deltas` stays empty from every real
parser. A streamed request that triggers tool calls still works for plain text, and the
same request via non-streaming `complete()` reports fully-formed tool calls — that's the
supported path for tool calling today.

## What was and wasn't verified live this session

- **Local (Ollama, `llama3.2:3b`)**: chat completion, streaming, structured output, and
  the full comparison-task suite were all run for real against a genuine local server.
  Native tool-calling reliability was *inconsistent* across two different request
  shapes tried this session — an exploratory raw request with no explicit `tool_choice`
  produced malformed JSON in `content` instead of a real `tool_calls` array once; the
  actual shipped adapter (which always sends an explicit `tool_choice`) was then run
  for real 4 separate times and correctly produced a well-formed `tool_calls` array
  every time. Both observations are reported — see `docs/MODEL_COMPARISON.md`.
- **OpenAI, Anthropic**: no `OPENAI_API_KEY`/`ANTHROPIC_API_KEY` was configured this
  session, so neither adapter was exercised against a real authenticated response.
  Both adapters *were* exercised against their real, live, unauthenticated endpoints
  (real `api.openai.com`/`api.anthropic.com` servers, no mock) — each returned a real,
  well-formed 401 error, which is genuine (if partial) confirmation that the endpoint
  path, base URL, and request shape reach the right place; it is not confirmation that
  a real authenticated call would succeed. Full wire-format translation (message/tool/
  structured-output encoding and response decoding) is unit-tested against hand-built
  fixtures reflecting each provider's real, current, fetched-live documentation. Do not
  treat either adapter as verified end-to-end until a real key-gated run — already
  written in `tests/integration/test_models_real_{openai,anthropic}.py`, currently
  skipped — has actually passed.
