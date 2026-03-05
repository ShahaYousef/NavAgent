"""
Short-term session memory for NavAgent.
Wraps LangGraph's MemorySaver to persist NavState across graph re-runs
within the same session (e.g. human-in-the-loop modifications).
Also provides a lightweight in-process store for agent-to-agent context sharing.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, Optional

from langgraph.checkpoint.memory import MemorySaver


class ShortTermMemory:
    """
    Wraps LangGraph MemorySaver and provides a per-session context store.
    One instance per application lifetime (shared across sessions via thread_id).
    """

    def __init__(self) -> None:
        self._checkpointer = MemorySaver()
        # Per-session ephemeral store: session_id -> {key: value}
        self._store: Dict[str, Dict[str, Any]] = {}

    @property
    def checkpointer(self) -> MemorySaver:
        """Return the LangGraph MemorySaver (pass to graph.compile(checkpointer=...))."""
        return self._checkpointer

    def new_session(self) -> str:
        """Generate and register a new session ID."""
        sid = str(uuid.uuid4())
        self._store[sid] = {}
        return sid

    def set(self, session_id: str, key: str, value: Any) -> None:
        """Store an arbitrary value in the session's ephemeral context."""
        if session_id not in self._store:
            self._store[session_id] = {}
        self._store[session_id][key] = value

    def get(self, session_id: str, key: str, default: Any = None) -> Any:
        """Retrieve a value from the session's ephemeral context."""
        return self._store.get(session_id, {}).get(key, default)

    def get_all(self, session_id: str) -> Dict[str, Any]:
        """Return the entire ephemeral context for a session."""
        return dict(self._store.get(session_id, {}))

    def clear(self, session_id: str) -> None:
        """Clear ephemeral context for a session (but keep checkpointer state)."""
        self._store.pop(session_id, None)

    def get_thread_config(self, session_id: str) -> Dict[str, Any]:
        """Return the LangGraph thread config dict for this session."""
        return {"configurable": {"thread_id": session_id}}


# Module-level singleton
_MEMORY: Optional[ShortTermMemory] = None


def get_short_term_memory() -> ShortTermMemory:
    global _MEMORY
    if _MEMORY is None:
        _MEMORY = ShortTermMemory()
    return _MEMORY
