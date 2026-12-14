"""Per-run interruption control and immutable read-only snapshots."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Literal

ControlState = Literal["active", "cancellation_pending", "interrupted", "closed"]
InterruptionCause = Literal["cancellation", "timeout"]
TimeoutScope = Literal["plan", "operation"]
WorkScope = Literal["plan_execution", "post_interruption_follow_up", "closed"]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_timestamp(value: datetime, field_name: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be a timezone-aware datetime.")


def _validate_non_empty(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")


@dataclass(frozen=True)
class ControlEvent:
    """One immutable, locally sequenced control event."""

    run_id: str
    sequence: int
    timestamp: datetime
    event_type: str
    request_id: str | None = None
    cause: InterruptionCause | None = None
    timeout_scope: TimeoutScope | None = None
    deadline: datetime | None = None
    data: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _validate_non_empty(self.run_id, "run_id")
        if self.sequence < 1:
            raise ValueError("Event sequence must be positive.")
        _validate_timestamp(self.timestamp, "timestamp")
        if not self.event_type:
            raise ValueError("event_type must be non-empty.")
        if self.request_id is not None:
            _validate_non_empty(self.request_id, "request_id")
        if self.deadline is not None:
            _validate_timestamp(self.deadline, "deadline")
        if self.timeout_scope is not None and self.timeout_scope not in {"plan", "operation"}:
            raise ValueError(f"Unsupported timeout scope: {self.timeout_scope}.")
        if self.cause is not None and self.cause not in {"cancellation", "timeout"}:
            raise ValueError(f"Unsupported interruption cause: {self.cause}.")
        if any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in self.data.items()
        ):
            raise TypeError("Control-event data must map strings to strings.")
        object.__setattr__(self, "data", MappingProxyType(dict(self.data)))


@dataclass(frozen=True)
class ExecutionControlView:
    """Immutable projection of the control state; it grants no control authority."""

    run_id: str
    state: ControlState
    interruption_cause: InterruptionCause | None
    interruption_sequence: int | None
    pending_request_id: str | None
    scope: WorkScope
    remaining_time_seconds: float | None = None


@dataclass(frozen=True)
class ControlResult:
    """Outcome returned by a control operation."""

    accepted: bool
    idempotent: bool
    reason: str | None
    state: ControlState
    event_sequence: int | None = None


class ExecutionControl:
    """Serialize interruption requests and acknowledgements for one run.

    This initial implementation is deliberately synchronous. It does not
    provide cross-thread/process synchronization, timeout detection, or forced
    interruption of running callables. The injected clock is used only for
    event timestamps; event sequence numbers define authoritative ordering.
    """

    def __init__(
        self,
        *,
        run_id: str,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        _validate_non_empty(run_id, "run_id")
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable.")
        self._run_id = run_id
        self._clock = clock or _utc_now
        self._state: ControlState = "active"
        self._interruption_cause: InterruptionCause | None = None
        self._interruption_sequence: int | None = None
        self._pending_request_id: str | None = None
        self._request_status: dict[str, str] = {}
        self._events: list[ControlEvent] = []
        self._scope_closed = False

    @property
    def state(self) -> ControlState:
        return self._state

    @property
    def events(self) -> tuple[ControlEvent, ...]:
        return tuple(self._events)

    def request_cancel(self, request_id: str) -> ControlResult:
        _validate_non_empty(request_id, "request_id")

        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, reason="already_closed")

        previous = self._request_status.get(request_id)
        if previous is not None:
            reason = None if previous == "pending" else f"request_{previous}"
            return self._result(
                accepted=previous == "pending", idempotent=True, reason=reason
            )
        if self._state == "interrupted":
            return self._result(accepted=False, reason="already_interrupted")
        if self._state == "cancellation_pending":
            return self._result(accepted=False, reason="cancellation_already_pending")

        event = self._append_event("cancellation_requested", request_id=request_id)
        self._pending_request_id = request_id
        self._request_status[request_id] = "pending"
        self._state = "cancellation_pending"
        return self._result(accepted=True, event_sequence=event.sequence)

    def withdraw_cancel(self, request_id: str) -> ControlResult:
        _validate_non_empty(request_id, "request_id")
        if self._state == "interrupted":
            reason = (
                "already_acknowledged"
                if self._request_status.get(request_id) == "acknowledged"
                else "not_pending"
            )
            return self._result(accepted=False, reason=reason)
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, reason="already_closed")
        if self._pending_request_id != request_id:
            previous = self._request_status.get(request_id)
            reason = "already_acknowledged" if previous == "acknowledged" else "not_pending"
            return self._result(accepted=False, reason=reason)

        event = self._append_event("cancellation_withdrawn", request_id=request_id)
        self._request_status[request_id] = "withdrawn"
        self._pending_request_id = None
        self._state = "active"
        return self._result(accepted=True, event_sequence=event.sequence)

    def acknowledge_cancel(self, request_id: str) -> ControlResult:
        _validate_non_empty(request_id, "request_id")
        if self._state == "interrupted":
            return self._result(accepted=False, reason="already_interrupted")
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, reason="already_closed")
        if self._pending_request_id != request_id:
            previous = self._request_status.get(request_id)
            reason = (
                "already_withdrawn" if previous == "withdrawn" else "request_not_pending"
            )
            return self._result(accepted=False, reason=reason)

        event = self._append_event(
            "interruption_acknowledged", request_id=request_id, cause="cancellation"
        )
        self._request_status[request_id] = "acknowledged"
        self._pending_request_id = None
        self._set_interrupted("cancellation", event.sequence)
        return self._result(accepted=True, event_sequence=event.sequence)

    def acknowledge_timeout(
        self,
        *,
        scope: TimeoutScope,
        deadline: datetime,
    ) -> ControlResult:
        if scope not in {"plan", "operation"}:
            raise ValueError(f"Unsupported timeout scope: {scope}.")
        _validate_timestamp(deadline, "deadline")
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, reason="already_closed")

        was_interrupted = self._state == "interrupted"
        superseded_request_id = (
            self._pending_request_id if not was_interrupted else None
        )
        specifications: list[Mapping[str, object]] = [
            {
                "event_type": "timeout_occurred",
                "cause": "timeout",
                "timeout_scope": scope,
                "deadline": deadline,
                "data": {"effective": str(not was_interrupted)},
            }
        ]
        if superseded_request_id is not None:
            specifications.append(
                {
                    "event_type": "cancellation_no_longer_applicable",
                    "request_id": superseded_request_id,
                    "data": {"reason": "timeout_superseded"},
                }
            )
        events = self._append_events(tuple(specifications))
        event = events[0]
        if not was_interrupted:
            if superseded_request_id is not None:
                self._request_status[superseded_request_id] = "superseded"
                self._pending_request_id = None
            self._set_interrupted("timeout", event.sequence)
        return self._result(
            accepted=True,
            reason=(
                None
                if self._interruption_sequence == event.sequence
                else "secondary_interruption"
            ),
            event_sequence=event.sequence,
        )

    def close(self) -> ControlResult:
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, idempotent=True, reason="already_closed")

        request_id = self._pending_request_id
        specifications: list[Mapping[str, object]] = []
        if request_id is not None:
            specifications.append(
                {
                    "event_type": "cancellation_no_longer_applicable",
                    "request_id": request_id,
                    "data": {"reason": "execution_completed"},
                }
            )
        specifications.append({"event_type": "control_closed"})
        events = self._append_events(tuple(specifications))

        if request_id is not None:
            self._request_status[request_id] = "not_applicable"
            self._pending_request_id = None
        if self._state == "active" or self._state == "cancellation_pending":
            self._state = "closed"
        # An acknowledged interruption remains the terminal control state;
        # closure changes the permitted work scope, not its interruption cause.
        self._scope_closed = True
        return self._result(accepted=True, event_sequence=events[-1].sequence)

    def view(self) -> ExecutionControlView:
        if self._scope_closed or self._state == "closed":
            scope: WorkScope = "closed"
        elif self._state == "interrupted":
            scope = "post_interruption_follow_up"
        else:
            scope = "plan_execution"
        return ExecutionControlView(
            run_id=self._run_id,
            state=self._state,
            interruption_cause=self._interruption_cause,
            interruption_sequence=self._interruption_sequence,
            pending_request_id=self._pending_request_id,
            scope=scope,
            remaining_time_seconds=None,
        )

    def _set_interrupted(self, cause: InterruptionCause, sequence: int) -> None:
        self._state = "interrupted"
        self._interruption_cause = cause
        self._interruption_sequence = sequence

    def _append_event(
        self,
        event_type: str,
        *,
        request_id: str | None = None,
        cause: InterruptionCause | None = None,
        timeout_scope: TimeoutScope | None = None,
        deadline: datetime | None = None,
        data: Mapping[str, str] | None = None,
    ) -> ControlEvent:
        return self._append_events(
            (
                {
                    "event_type": event_type,
                    "request_id": request_id,
                    "cause": cause,
                    "timeout_scope": timeout_scope,
                    "deadline": deadline,
                    "data": data or {},
                },
            )
        )[0]

    def _append_events(
        self,
        specifications: tuple[Mapping[str, object], ...],
    ) -> tuple[ControlEvent, ...]:
        """Build every event before appending any, so failed transitions leave no partial log."""
        pending: list[ControlEvent] = []
        first_sequence = len(self._events) + 1
        for offset, specification in enumerate(specifications):
            timestamp = self._clock()
            _validate_timestamp(timestamp, "clock timestamp")
            event = ControlEvent(
                run_id=self._run_id,
                sequence=first_sequence + offset,
                timestamp=timestamp,
                **dict(specification),
            )
            pending.append(event)
        self._events.extend(pending)
        return tuple(pending)

    def _result(
        self,
        *,
        accepted: bool,
        idempotent: bool = False,
        reason: str | None = None,
        event_sequence: int | None = None,
    ) -> ControlResult:
        return ControlResult(
            accepted=accepted,
            idempotent=idempotent,
            reason=reason,
            state=self._state,
            event_sequence=event_sequence,
        )
