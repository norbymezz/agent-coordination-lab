"""In-memory ownership registry for Coordinator executions."""

from __future__ import annotations

import threading


class RunOwnershipError(Exception):
    """Base exception for run ownership errors."""


class DuplicateRunOwnershipError(RunOwnershipError):
    """Raised when a run already has an owner."""


class RunOwnershipRegistry:
    """Maintain immutable run-to-session ownership associations."""

    def __init__(self) -> None:
        self._owners: dict[str, str] = {}
        self._lock = threading.RLock()

    def register(self, run_id: str, owner_session_id: str) -> None:
        """Register the session that owns a run."""

        self._validate_identifier(run_id, "run_id")
        self._validate_identifier(owner_session_id, "owner_session_id")

        with self._lock:
            if run_id in self._owners:
                raise DuplicateRunOwnershipError(
                    f"Run {run_id!r} already has an owner."
                )

            self._owners[run_id] = owner_session_id

    def resolve(self, run_id: str) -> str | None:
        """Return the owning session, or None if the run is unknown."""

        self._validate_identifier(run_id, "run_id")

        with self._lock:
            return self._owners.get(run_id)

    @staticmethod
    def _validate_identifier(value: str, name: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a non-empty string.")
