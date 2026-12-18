"""Conversational memory for Sales Ops Research (Day 13).

A bounded per-session history of user/assistant turns. Memory decides what to
remember (recent turns, capped) and what to forget (older turns, dropped).
"""

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True)
class Turn:
    """One user/assistant exchange."""

    user: str
    assistant: str


class ConversationMemory:
    """Bounded conversation memory keyed by session."""

    def __init__(self, max_turns: int = 6) -> None:
        self._max_turns = max_turns
        self._sessions: dict[str, deque[Turn]] = {}

    def history_text(self, session_id: str) -> str:
        """Render recent turns as prompt-ready text (empty if none)."""
        turns = self._sessions.get(session_id)
        if not turns:
            return ""
        lines: list[str] = []
        for turn in turns:
            lines.append(f"User: {turn.user}")
            lines.append(f"Assistant: {turn.assistant}")
        return "\n".join(lines)

    def add(self, session_id: str, user: str, assistant: str) -> None:
        """Record a turn, evicting the oldest when over budget."""
        turns = self._sessions.setdefault(session_id, deque(maxlen=self._max_turns))
        turns.append(Turn(user=user, assistant=assistant))

    def clear(self, session_id: str) -> None:
        """Forget everything for a session."""
        self._sessions.pop(session_id, None)

    def turn_count(self, session_id: str) -> int:
        """Number of stored turns for a session."""
        return len(self._sessions.get(session_id, ()))
