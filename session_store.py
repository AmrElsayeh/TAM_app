"""
session_store.py
----------------
Lightweight in-memory session store.

Each session holds:
  - The PlannerAgent instance (carries conversation history)
  - The user's preferences
  - A timestamp for TTL-based cleanup

For production replace this with Redis or a DB-backed store.
"""

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from planner.logger import get_logger

log = get_logger(__name__)

SESSION_TTL_SECONDS = 60 * 60   # 1 hour


@dataclass
class Session:
    session_id: str
    agent: Any                           # PlannerAgent instance
    preferences: dict
    created_at: float = field(default_factory=time.time)
    last_used:  float = field(default_factory=time.time)

    def touch(self):
        self.last_used = time.time()

    def is_expired(self) -> bool:
        return (time.time() - self.last_used) > SESSION_TTL_SECONDS


_store: dict[str, Session] = {}


def create_session(agent, preferences: dict) -> str:
    session_id = str(uuid.uuid4())
    _store[session_id] = Session(
        session_id=session_id,
        agent=agent,
        preferences=preferences,
    )
    log.info(f"Session created: {session_id}")
    return session_id


def get_session(session_id: str) -> Session | None:
    session = _store.get(session_id)
    if session is None:
        return None
    if session.is_expired():
        log.info(f"Session expired: {session_id}")
        del _store[session_id]
        return None
    session.touch()
    return session


def delete_session(session_id: str) -> bool:
    if session_id in _store:
        del _store[session_id]
        log.info(f"Session deleted: {session_id}")
        return True
    return False


def purge_expired():
    """Remove all expired sessions. Call periodically."""
    expired = [sid for sid, s in _store.items() if s.is_expired()]
    for sid in expired:
        del _store[sid]
    if expired:
        log.info(f"Purged {len(expired)} expired session(s)")