
"""In-memory session management."""

from __future__ import annotations

from uuid import uuid4

from coordinator.interaction.models import Session, utc_now


class SessionNotFoundError(KeyError):
    """Raised when a session does not exist."""


class SessionManager:
    """Manage interaction sessions in memory."""

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}

    def create_session(self) -> Session:
        session = Session(session_id=str(uuid4()))
        self._sessions[session.session_id] = session
        return session

    def get_session(self, session_id: str) -> Session:
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id must be a non-empty string.")

        try:
            return self._sessions[session_id]
        except KeyError:
            raise SessionNotFoundError(session_id) from None

    def touch_session(self, session_id: str) -> Session:
        session = self.get_session(session_id)
        session.last_activity_at = utc_now()
        return session

    def set_current_request(
        self,
        session_id: str,
        request_id: str | None,
    ) -> Session:
        session = self.get_session(session_id)

        if request_id is not None:
            if not isinstance(request_id, str) or not request_id.strip():
                raise ValueError(
                    "request_id must be a non-empty string or None."
                )

            if request_id not in session.request_ids:
                raise ValueError(
                    "request_id does not belong to this session."
                )

        session.current_request_id = request_id
        session.last_activity_at = utc_now()
        return session

    def register_request(
        self,
        session_id: str,
        request_id: str,
    ) -> Session:
        session = self.get_session(session_id)

        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string.")

        if request_id in session.request_ids:
            raise ValueError("request_id is already registered.")

        session.request_ids.append(request_id)
        session.last_activity_at = utc_now()
        return session
