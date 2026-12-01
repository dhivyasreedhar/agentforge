"""The universal, tool-agnostic execution engine: `ToolRegistry` (register/discover),
`ToolExecutor` (validate, resolve `$ref` arguments, enforce permissions/approval/
idempotency, run with timeout+retry, trace every attempt), and the adapters under
`agentforge.tools.adapters` for each `ToolSourceKind`. Concrete, pre-registered tools
(GitHub, Postgres, retrieval, source/log search) live in `agentforge.integrations`.
See `docs/TOOLS.md` for how to register a new tool without touching this package.
"""
