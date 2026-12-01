"""One adapter per `ToolSourceKind`. Each adapter's `build_*` function returns a
`(ToolDefinition, ToolHandler)` pair ready to hand to `ToolRegistry.register` — the
executor and registry never import or know about any specific adapter.
"""
