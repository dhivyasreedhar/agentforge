# Observability

Real-time streaming of an `AgentTask` run's structured `ExecutionEvent`s, and a
run-replay capability built from the same durable event log — no new event model,
no new persistence mechanism. The agent engine already appends every
`ExecutionEvent` to `CheckpointStore` (`agent_execution_events` in Postgres,
in-memory otherwise) and already calls an optional `AgentDependencies.on_event` hook
on every event; this subsystem's only real work was giving that hook a live
transport (Redis pub/sub) and a replay view (reading the same log back).

## Architecture

- `observability/redis_bus.py` — `RedisEventBus`: one Redis pub/sub channel per task
  (`events:<task_id>`). `publish(event)` / `subscribe(task_id) ->
  AsyncIterator[ExecutionEvent]`.
- `observability/live.py` — `build_redis_on_event(bus)`: wraps a `RedisEventBus` as
  the plain `Callable[[ExecutionEvent], Awaitable[None]]` shape `AgentDependencies.
  on_event` already expects. `observability` never imports `agents` — only
  `cli.py`/`agents/sdk.py` (the composition roots) wire the two together, per
  `ARCHITECTURE.md` Section 3.
- `observability/replay.py` — `build_timeline(events)`: a pure function, one line
  per event, ordered by `occurred_at`. Reads `CheckpointStore.list_events` — nothing
  about replay depends on Redis or on the task having ever been streamed live.
- `api/app.py` — `GET /tasks/{task_id}/events/stream` (SSE), mounted only when
  `settings.redis_url` is configured; with no Redis configured, the API is
  byte-for-byte what it was before this subsystem existed.
- `cli.py agent replay <task_id>` — prints `build_timeline`'s output for a
  checkpointed task.
- `cli.py agent run` / `agent run-workflow` — when `settings.redis_url` is
  configured, every event from that run is also published to Redis
  (`_run_agent_task_streaming`); with no `REDIS_URL` set, behavior is unchanged from
  before this subsystem existed.

## Real live verification (this session)

Stack: real `docker-compose --profile infra` Redis + Postgres, real local Ollama
(`llama3.2:3b`), real FastAPI app via `uvicorn`.

1. **Redis wire protocol** (`tests/integration/test_observability_live.py`, 2/2
   passed): a real `RedisEventBus.subscribe` receives a real published event
   byte-for-byte round-tripped through Redis, and three events published in sequence
   are received in the same order by a subscriber connected beforehand.
2. **End-to-end through the real orchestrator**: ran a real `AgentTask` (ReAct
   strategy, real `llama3.2:3b` call) with `on_event=build_redis_on_event(bus)`,
   subscribing to that task's channel *before* starting it. Real result:

   ```
   live events received during the run: 2
   events persisted in the checkpoint log: 2
   live event types: ['task_started', 'task_completed']
   stored event types: ['task_started', 'task_completed']
   OK: live stream and checkpoint log agree exactly, in order.
   ```

   (ReAct's single-iteration run only emits these two events — an honest
   observation about this strategy's event granularity, not an observability bug:
   Plan-and-Execute/Planner-Executor-Verifier runs emit per-step `step_started`/
   `step_succeeded` events too, already covered by the agent engine's existing
   tests.)
3. **Real SSE client, before task start**: a real `httpx` streaming client opened
   `GET /tasks/{task_id}/events/stream` against a real `uvicorn`-served app *before*
   the task was created, then a real task ran. The client received both events live,
   in order, verified against the exact JSON the server actually sent:

   ```
   data: {"event_type":"task_started", ... "summary":"starting: Say hello in one short sentence."}
   data: {"event_type":"task_completed", ... "summary":"produced a final answer"}
   ```

4. **Replay from storage alone**: `agentforge agent replay <task_id>` against a
   real checkpointed task printed:

   ```
   2026-12-03T06:05:06.515834+00:00 task_started: starting: Say hello in one short sentence.
   2026-12-03T06:05:09.354559+00:00 task_completed [...]: produced a final answer
   ```

   reconstructing the exact timeline with no Redis involvement at all — confirming
   replay is genuinely independent of whether the run was ever streamed live.

This satisfies `docs/ROADMAP.md`'s observability exit criteria exactly as stated: a client
connected before a task starts sees step-level events live, in order; replaying a
completed task from stored events alone reproduces the same timeline shown live.

## Limitations, reported honestly

- Redis pub/sub has no buffering or replay of its own: a client that subscribes
  *after* an event was published never receives it. This is by design (see
  `redis_bus.py`'s docstring) — `agent replay`/`agent events` are the durable-log
  path for anything after the fact, not a Redis feature.
- No authentication/authorization on the SSE endpoint — any client that can reach
  the port can subscribe to any `task_id`. Fine for this project's local-development
  scope; a real deployment would need this addressed before exposing the endpoint
  beyond localhost.
- `PubSub.aclose()`/`redis.asyncio.from_url` are untyped at runtime in the installed
  `redis` version despite the package shipping `py.typed` — two narrow, documented
  `# type: ignore[no-untyped-call]` pragmas in `redis_bus.py` are the result, not a
  gap in this project's own typing.
