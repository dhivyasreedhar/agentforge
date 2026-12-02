from __future__ import annotations

from agentforge.memory.session import SessionMemory
from agentforge.memory.store import InMemoryMemoryStore


async def test_append_turn_and_get_history_preserves_order() -> None:
    session = SessionMemory(InMemoryMemoryStore())
    await session.append_turn(session_id="s1", role="user", content="hello")
    await session.append_turn(session_id="s1", role="assistant", content="hi there")
    history = await session.get_history("s1")
    assert [h.content for h in history] == ["hello", "hi there"]
    assert [h.metadata["role"] for h in history] == ["user", "assistant"]


async def test_history_is_scoped_by_session_id() -> None:
    session = SessionMemory(InMemoryMemoryStore())
    await session.append_turn(session_id="s1", role="user", content="a")
    await session.append_turn(session_id="s2", role="user", content="b")
    assert len(await session.get_history("s1")) == 1
    assert len(await session.get_history("s2")) == 1
