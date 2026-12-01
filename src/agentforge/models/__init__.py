"""Model Gateway: a provider-independent `ModelProvider` interface (chat completion,
structured output, tool calling, streaming, usage accounting, capability discovery),
real adapters for OpenAI, Anthropic, and local/OpenAI-compatible servers (`providers/`),
a config-driven model capability registry (`capability_registry.py`), configurable
pricing (`pricing.py`), context-window checks, retries/timeouts/rate-limit handling,
a simple (non-adaptive) routing baseline (`router.py`), opt-in response caching
(`caching.py`), and reproducible model-comparison tasks (`comparison.py`). Real as of
Phase 3. See `docs/MODEL_PROVIDERS.md` for how to add a new provider.
"""
