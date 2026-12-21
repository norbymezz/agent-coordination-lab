
"""In-memory request lifecycle management."""

from __future__ import annotations

from uuid import uuid4

from coordinator.information_resolution import ResolutionContext
from coordinator.interaction.models import (
    ACTIVE_REQUEST_STATUSES,
    TERMINAL_REQUEST_STATUSES,
    InteractionRequest,
    RequestStatus,
    utc_now,
)
from coordinator.interaction.session_manager import (
    SessionManager,
)


class RequestNotFoundError(KeyError):
    """Raised when a request does not exist."""


class ActiveRequestError(RuntimeError):
    """Raised when a session already has an active request."""


class InvalidRequestTransitionError(ValueError):
    """Raised when a request status transition is invalid."""


_UNSET = object()


_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "received": frozenset({
        "awaiting_parameters",
        "awaiting_approval",
        "rejected",
        "failed",
    }),
    "awaiting_parameters": frozenset({
        "awaiting_parameters",
        "awaiting_approval",
        "failed",
        "cancelled",
    }),
    "awaiting_approval": frozenset({
        "awaiting_approval",
        "executing",
        "rejected",
        "failed",
        "cancelled",
    }),
    "executing": frozenset({
        "completed",
        "failed",
        "cancelled",
    }),
    "completed": frozenset(),
    "failed": frozenset(),
    "cancelled": frozenset(),
    "rejected": frozenset(),
}


class RequestManager:
    """Manage interaction requests and their lifecycle in memory."""

    def __init__(self, session_manager: SessionManager) -> None:
        if not isinstance(session_manager, SessionManager):
            raise TypeError("session_manager must be a SessionManager.")

        self._session_manager = session_manager
        self._requests: dict[str, InteractionRequest] = {}

    def create_request(
        self,
        session_id: str,
        original_text: str,
    ) -> InteractionRequest:
        session = self._session_manager.get_session(session_id)

        if session.current_request_id is not None:
            current = self.get_request(session.current_request_id)
            if current.status in ACTIVE_REQUEST_STATUSES:
                raise ActiveRequestError(
                    "The session already has an active request."
                )

        request = InteractionRequest(
            request_id=str(uuid4()),
            session_id=session_id,
            original_text=original_text,
        )

        self._requests[request.request_id] = request
        self._session_manager.register_request(
            session_id,
            request.request_id,
        )
        self._session_manager.set_current_request(
            session_id,
            request.request_id,
        )
        return request

    def get_request(self, request_id: str) -> InteractionRequest:
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string.")

        try:
            return self._requests[request_id]
        except KeyError:
            raise RequestNotFoundError(request_id) from None

    def get_session_requests(
        self,
        session_id: str,
    ) -> tuple[InteractionRequest, ...]:
        session = self._session_manager.get_session(session_id)
        return tuple(
            self._requests[request_id]
            for request_id in session.request_ids
        )


    def transition_request(
        self,
        request_id: str,
        new_status: RequestStatus,
        *,
        interpretation: object = _UNSET,
        plan: object = _UNSET,
        missing_parameters: object = _UNSET,
        resolution_context: object = _UNSET,
        question: object = _UNSET,
        run_id: object = _UNSET,
        error_code: object = _UNSET,
    ) -> InteractionRequest:
        request = self.get_request(request_id)

        allowed = _ALLOWED_TRANSITIONS[request.status]
        if new_status not in allowed:
            raise InvalidRequestTransitionError(
                f"Cannot transition request from "
                f"{request.status!r} to {new_status!r}."
            )

        # Validate all supplied values before mutating the request.
        validated_resolution_context = _UNSET
        if resolution_context is not _UNSET:
            if not isinstance(resolution_context, ResolutionContext):
                raise TypeError(
                    "resolution_context must be a ResolutionContext."
                )
            validated_resolution_context = resolution_context

        validated_missing_parameters = _UNSET
        if missing_parameters is not _UNSET:
            validated_missing_parameters = tuple(missing_parameters)
            if not all(
                isinstance(item, str) and item.strip()
                for item in validated_missing_parameters
            ):
                raise ValueError(
                    "missing_parameters must contain non-empty strings."
                )

        if question is not _UNSET:
            if question is not None and not isinstance(question, str):
                raise TypeError("question must be a string or None.")

        if run_id is not _UNSET:
            if run_id is not None and (
                not isinstance(run_id, str) or not run_id.strip()
            ):
                raise ValueError(
                    "run_id must be a non-empty string or None."
                )

        if error_code is not _UNSET:
            if error_code is not None and (
                not isinstance(error_code, str) or not error_code.strip()
            ):
                raise ValueError(
                    "error_code must be a non-empty string or None."
                )

        # Apply changes only after every validation has succeeded.
        if validated_resolution_context is not _UNSET:
            request.resolution_context = validated_resolution_context

        if validated_missing_parameters is not _UNSET:
            request.missing_parameters = validated_missing_parameters

        if question is not _UNSET:
            request.question = question

        if run_id is not _UNSET:
            request.run_id = run_id

        if error_code is not _UNSET:
            request.error_code = error_code

        if interpretation is not _UNSET:
            request.interpretation = interpretation

        if plan is not _UNSET:
            request.plan = plan

        request.status = new_status
        request.updated_at = utc_now()

        if new_status in TERMINAL_REQUEST_STATUSES:
            self._session_manager.set_current_request(
                request.session_id,
                None,
            )
        else:
            self._session_manager.touch_session(request.session_id)

        return request

    def update_resolution_context(
        self,
        request_id: str,
        resolution_context: ResolutionContext,
    ) -> InteractionRequest:
        """Replace the accumulated information-resolution context."""
        if not isinstance(resolution_context, ResolutionContext):
            raise TypeError(
                "resolution_context must be a ResolutionContext."
            )

        request = self.get_request(request_id)
        request.resolution_context = resolution_context
        request.updated_at = utc_now()
        self._session_manager.touch_session(request.session_id)
        return request

    def add_response(
        self,
        request_id: str,
        response: str,
    ) -> InteractionRequest:
        request = self.get_request(request_id)

        if not isinstance(response, str):
            raise TypeError("response must be a string.")

        if not response.strip():
            raise ValueError("response must not be empty.")

        if request.status != "awaiting_parameters":
            raise InvalidRequestTransitionError(
                "Responses can only be added while awaiting parameters."
            )

        request.responses.append(response)
        request.updated_at = utc_now()
        self._session_manager.touch_session(request.session_id)

        return request

    def get_session(self, session_id: str):
        """Return the session associated with this request manager."""
        return self._session_manager.get_session(session_id)

    def create_session(self) -> Session:
        """Create a new interaction session."""
        return self._session_manager.create_session()