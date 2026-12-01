"""One adapter per provider, each implementing the `ModelProvider` Protocol by shape
only (no shared base class). `openai.py` and `local_openai_compatible.py` share
translation/transport code (`_openai_wire.py`) since both speak the OpenAI-compatible
wire format; `anthropic.py` has its own, genuinely different wire format.
"""
