
"""In-memory interaction models."""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Literal

from coordinator.information_resolution import ResolutionContext

if TYPE_CHECKING:
    from coordinator.catalog_resolver import CatalogResolution
    from coordinator.plan import Plan
    from coordinator.request_interpreter import RequestInterpretation


RequestStatus = Literal[
    "received",
    "awaiting_parameters",
    "awaiting_approval",
    "executing",
    "completed",
    "failed",
    "cancelled",
    "rejected",
]

TERMINAL_REQUEST_STATUSES = frozenset({
    "completed",
    "failed",
    "cancelled",
    "rejected",
})

ACTIVE_REQUEST_STATUSES = frozenset({
    "received",
    "awaiting_parameters",
    "awaiting_approval",
    "executing",
})


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class PlanRevision:
    """Identifies a specific immutable revision of a plan."""

    plan_id: str
    revision: int
    digest: str

    def __post_init__(self) -> None:
        _validate_text(self.plan_id, "plan_id")

        if isinstance(self.revision, bool) or not isinstance(
            self.revision, int
        ):
            raise TypeError("revision must be an integer.")
        if self.revision < 1:
            raise ValueError("revision must be positive.")

        if not isinstance(self.digest, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.digest
        ):
            raise ValueError("digest must be a SHA-256 hexadecimal digest.")


@dataclass(frozen=True, slots=True)
class PlanApproval:
    """Records explicit approval of a specific plan revision."""

    request_id: str
    plan_id: str
    approved_revision: int
    digest: str
    approved_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        _validate_text(self.request_id, "request_id")
        _validate_text(self.plan_id, "plan_id")

        if isinstance(self.approved_revision, bool) or not isinstance(
            self.approved_revision, int
        ):
            raise TypeError("approved_revision must be an integer.")
        if self.approved_revision < 1:
            raise ValueError("approved_revision must be positive.")

        if not isinstance(self.digest, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.digest
        ):
            raise ValueError("digest must be a SHA-256 hexadecimal digest.")

        _validate_datetime(self.approved_at, "approved_at")

def _validate_text(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")


def _validate_datetime(value: datetime, name: str) -> None:
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime.")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware.")


@dataclass(slots=True)
class Session:
    """One interaction session between a client and the service."""

    session_id: str
    created_at: datetime = field(default_factory=utc_now)
    last_activity_at: datetime = field(default_factory=utc_now)
    current_request_id: str | None = None
    request_ids: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        _validate_text(self.session_id, "session_id")
        _validate_datetime(self.created_at, "created_at")
        _validate_datetime(self.last_activity_at, "last_activity_at")

        self.request_ids = list(self.request_ids)
        if not all(
            isinstance(item, str) and item.strip()
            for item in self.request_ids
        ):
            raise ValueError("request_ids must contain non-empty strings.")

        if len(self.request_ids) != len(set(self.request_ids)):
            raise ValueError("request_ids must not contain duplicates.")

        if self.current_request_id is not None:
            _validate_text(self.current_request_id, "current_request_id")
            if self.current_request_id not in self.request_ids:
                raise ValueError(
                    "current_request_id must belong to request_ids."
                )


@dataclass(slots=True)
class InteractionRequest:
    """One user request and its interaction lifecycle."""

    request_id: str
    session_id: str
    original_text: str
    responses: list[str] = field(default_factory=list)
    status: RequestStatus = "received"
    interpretation: RequestInterpretation | None = None
    plan: Plan | None = None
    missing_parameters: tuple[str, ...] = ()
    resolution_context: ResolutionContext = field(
        default_factory=ResolutionContext
    )
    question: str | None = None
    run_id: str | None = None
    error_code: str | None = None
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        _validate_text(self.request_id, "request_id")
        _validate_text(self.session_id, "session_id")
        _validate_text(self.original_text, "original_text")
        self.responses = list(self.responses)

        if not all(
            isinstance(item, str) and item.strip()
            for item in self.responses
        ):
            raise ValueError(
                "responses must contain non-empty strings."
            )

        _validate_datetime(self.created_at, "created_at")
        _validate_datetime(self.updated_at, "updated_at")

        if self.status not in {
            "received",
            "awaiting_parameters",
            "awaiting_approval",
            "executing",
            "completed",
            "failed",
            "cancelled",
            "rejected",
        }:
            raise ValueError("Invalid request status.")

        if not isinstance(self.resolution_context, ResolutionContext):
            raise TypeError(
                "resolution_context must be a ResolutionContext."
            )

        self.missing_parameters = tuple(self.missing_parameters)
        if not all(
            isinstance(item, str) and item.strip()
            for item in self.missing_parameters
        ):
            raise ValueError(
                "missing_parameters must contain non-empty strings."
            )

        if self.question is not None and not isinstance(self.question, str):
            raise TypeError("question must be a string or None.")

        if self.run_id is not None:
            _validate_text(self.run_id, "run_id")

        if self.error_code is not None:
            _validate_text(self.error_code, "error_code")
