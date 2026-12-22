
"""In-memory broker for remote consent interactions."""

from __future__ import annotations

import time
from dataclasses import dataclass
from threading import Condition
from typing import Literal
from uuid import uuid4
from datetime import datetime, timezone

from coordinator.authorization import ConsentDecision
from coordinator.catalog import EffectDefinition


ConsentRequestStatus = Literal[
    "pending", "approved", "denied", "expired", "unavailable"
]
ConsentResponse = Literal["approved", "denied"]


def _required_text(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")


@dataclass(frozen=True, slots=True)
class ConsentEffectView:
    """Safe, presentation-oriented description of one declared effect."""

    description: str
    scope: str
    persistence: str
    reversibility: str

    def __post_init__(self) -> None:
        for name in ("description", "scope", "persistence", "reversibility"):
            _required_text(getattr(self, name), name)

    @classmethod
    def from_definition(cls, effect: EffectDefinition) -> ConsentEffectView:
        if not isinstance(effect, EffectDefinition):
            raise TypeError("effect must be an EffectDefinition.")
        return cls(
            description=effect.description,
            scope=effect.scope,
            persistence=effect.persistence,
            reversibility=effect.reversibility,
        )


@dataclass(frozen=True, slots=True)
class ConsentPrompt:
    """Allowlisted information that may be presented to a remote user."""

    consent_request_id: str
    run_id: str
    plan_operation_id: str
    operation_id: str
    requirement_id: str
    requirement_description: str
    effects: tuple[ConsentEffectView, ...]

    def __post_init__(self) -> None:
        for name in (
            "consent_request_id",
            "run_id",
            "plan_operation_id",
            "operation_id",
            "requirement_id",
            "requirement_description",
        ):
            _required_text(getattr(self, name), name)

        effects = tuple(self.effects)
        if not all(isinstance(item, ConsentEffectView) for item in effects):
            raise TypeError("effects must contain ConsentEffectView values.")
        object.__setattr__(self, "effects", effects)


@dataclass(slots=True)
class _ConsentRequest:
    prompt: ConsentPrompt
    owner_session_id: str
    deadline: float
    created_at: datetime
    status: ConsentRequestStatus = "pending"
    decision: ConsentDecision | None = None
    resolved_at: datetime | None = None


class ConsentRequestNotPending(RuntimeError):
    """Raised when a response targets a request that is no longer pending."""


class ConsentRequestNotFoundError(KeyError):
    """Raised when a consent request does not exist."""


class ConsentBroker:
    """Thread-safe, in-memory broker; it does not decide authorization."""

    def __init__(self) -> None:
        self._condition = Condition()
        self._requests: dict[str, _ConsentRequest] = {}

    def open_request(
        self,
        *,
        owner_session_id: str,
        run_id: str,
        plan_operation_id: str,
        operation_id: str,
        requirement_id: str,
        requirement_description: str,
        effects: tuple[ConsentEffectView, ...] = (),
        timeout_seconds: float,
    ) -> ConsentPrompt:
        _required_text(owner_session_id, "owner_session_id")
        if isinstance(timeout_seconds, bool) or not isinstance(
            timeout_seconds, (int, float)
        ):
            raise TypeError("timeout_seconds must be a positive number.")
        if timeout_seconds <= 0 or not float(timeout_seconds) < float("inf"):
            raise ValueError("timeout_seconds must be finite and positive.")

        prompt = ConsentPrompt(
            consent_request_id=str(uuid4()),
            run_id=run_id,
            plan_operation_id=plan_operation_id,
            operation_id=operation_id,
            requirement_id=requirement_id,
            requirement_description=requirement_description,
            effects=effects,
        )
        request = _ConsentRequest(
            prompt=prompt,
            owner_session_id=owner_session_id,
            deadline=time.monotonic() + float(timeout_seconds),
            created_at=datetime.now(timezone.utc),
        )

        with self._condition:
            self._requests[prompt.consent_request_id] = request
            self._condition.notify_all()

        return prompt

    def get_pending(self, owner_session_id: str) -> tuple[ConsentPrompt, ...]:
        _required_text(owner_session_id, "owner_session_id")

        with self._condition:
            self._expire_pending()
            return tuple(
                request.prompt
                for request in self._requests.values()
                if request.owner_session_id == owner_session_id
                and request.status == "pending"
            )

    def respond(
        self,
        *,
        owner_session_id: str,
        consent_request_id: str,
        decision: ConsentResponse,
    ) -> ConsentRequestStatus:
        _required_text(owner_session_id, "owner_session_id")
        _required_text(consent_request_id, "consent_request_id")
        if decision not in ("approved", "denied"):
            raise ValueError("decision must be approved or denied.")

        with self._condition:
            request = self._get_request(consent_request_id)

            if request.owner_session_id != owner_session_id:
                raise PermissionError("Consent request belongs to another session.")

            self._expire_request(request)
            if request.status != "pending":
                raise ConsentRequestNotPending(
                    f"Consent request is {request.status}."
                )

            request.status = decision
            request.resolved_at = datetime.now(timezone.utc)
            request.decision = ConsentDecision(decision)
            self._condition.notify_all()
            return request.status

    def wait_for_decision(
        self, consent_request_id: str, timeout_seconds: float
    ) -> ConsentDecision:
        _required_text(consent_request_id, "consent_request_id")
        if isinstance(timeout_seconds, bool) or not isinstance(
            timeout_seconds, (int, float)
        ):
            raise TypeError("timeout_seconds must be a positive number.")
        if timeout_seconds <= 0 or not float(timeout_seconds) < float("inf"):
            raise ValueError("timeout_seconds must be finite and positive.")

        wait_deadline = time.monotonic() + float(timeout_seconds)

        with self._condition:
            request = self._get_request(consent_request_id)

            while request.status == "pending":
                self._expire_request(request)
                if request.status != "pending":
                    break

                remaining = min(
                    request.deadline - time.monotonic(),
                    wait_deadline - time.monotonic(),
                )
                if remaining <= 0:
                    if time.monotonic() >= request.deadline:
                        self._expire_request(request)
                    break

                self._condition.wait(remaining)

            if request.status == "approved":
                return ConsentDecision("approved")
            if request.status == "denied":
                return ConsentDecision("denied")
            if request.status == "expired":
                return ConsentDecision("unknown", "consent_timeout")
            if request.status == "unavailable":
                return ConsentDecision("unknown", "consent_unavailable")

            # The caller's wait expired before the request's own deadline.
            return ConsentDecision("unknown", "consent_wait_timeout")

    def mark_unavailable(self, consent_request_id: str) -> None:
        _required_text(consent_request_id, "consent_request_id")

        with self._condition:
            request = self._get_request(consent_request_id)
            self._expire_request(request)
            if request.status == "pending":
                request.status = "unavailable"
                request.resolved_at = datetime.now(timezone.utc)
                request.decision = ConsentDecision(
                    "unknown", "consent_unavailable"
                )
                self._condition.notify_all()

    def get_status(self, consent_request_id: str) -> ConsentRequestStatus:
        _required_text(consent_request_id, "consent_request_id")

        with self._condition:
            request = self._get_request(consent_request_id)
            self._expire_request(request)
            return request.status

    def _get_request(self, consent_request_id: str) -> _ConsentRequest:
        try:
            return self._requests[consent_request_id]
        except KeyError:
            raise ConsentRequestNotFoundError(
                "Unknown consent request."
            ) from None

    def _expire_request(self, request: _ConsentRequest) -> None:
        if (
            request.status == "pending"
            and time.monotonic() >= request.deadline
        ):
            request.status = "expired"
            request.resolved_at = datetime.now(timezone.utc)
            request.decision = ConsentDecision("unknown", "consent_timeout")
            self._condition.notify_all()

    def _expire_pending(self) -> None:
        for request in self._requests.values():
            self._expire_request(request)

    def get_history(self, owner_session_id: str) -> tuple[_ConsentRequest, ...]:
        _required_text(owner_session_id, "owner_session_id")

        with self._condition:
            for request in self._requests.values():
                if request.owner_session_id == owner_session_id:
                    self._expire_request(request)

            return tuple(
                request
                for request in self._requests.values()
                if request.owner_session_id == owner_session_id
            )
