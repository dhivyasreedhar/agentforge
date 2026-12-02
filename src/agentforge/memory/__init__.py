"""Memory & context management (Phase 8). Five memory kinds behind one swappable
`core.protocols.MemoryStore`: `working` (active task scratch), `session`
(conversation history), `episodic` (completed-investigation summaries), `semantic`
(validated persistent facts, gated by `write_policy.MemoryWritePolicy` so an
ungrounded model assertion is never promoted to a fact), and `procedural` (reusable
successful workflows). `context.ContextAssembler` combines all of these plus system
instructions/task/tool definitions/tool results into one deterministic, token-
budgeted prompt. See `docs/MEMORY.md`.
"""
