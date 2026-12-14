"""Per-run interruption control and immutable read-only snapshots."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Literal

from coordinator.event_stream import (
    EventEmitter, EventSpecification, EventStream, PreparationResult, PreparedTransition,
)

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
    _canonical_event: object | None = field(default=None, repr=False, compare=False)

    @property
    def canonical_event(self):
        return self._canonical_event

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


class _ExecutionControlDraft:
    """Serialize interruption requests and acknowledgements for one run.

    This initial implementation is deliberately synchronous. It does not
    provide cross-thread/process synchronization, timeout detection, or forced
    interruption of running callables. The injected clock is used only for
    event timestamps; event sequence numbers define authoritative ordering.
    """

    def __init__(self, *, run_id: str, clock: Callable[[], datetime] | None = None) -> None:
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


@dataclass(frozen=True, slots=True)
class ExecutionControlState:
    """Complete immutable interruption-control state stored in EventStream."""

    state: ControlState = "active"
    interruption_cause: InterruptionCause | None = None
    pending_request_id: str | None = None
    request_status: Mapping[str, str] = field(default_factory=dict)
    scope_closed: bool = False
    interruption_deadline: datetime | None = None
    timeout_scope: TimeoutScope | None = None

    def __post_init__(self) -> None:
        if self.state not in {"active", "cancellation_pending", "interrupted", "closed"}:
            raise ValueError("Unsupported control state.")
        if self.interruption_cause not in {None, "cancellation", "timeout"}:
            raise ValueError("Unsupported interruption cause.")
        if self.pending_request_id is not None:
            _validate_non_empty(self.pending_request_id, "pending_request_id")
        if not isinstance(self.scope_closed, bool):
            raise TypeError("scope_closed must be a bool.")
        if self.interruption_deadline is not None:
            _validate_timestamp(self.interruption_deadline, "interruption_deadline")
        if self.timeout_scope not in {None, "plan", "operation"}:
            raise ValueError("Unsupported timeout scope.")
        if not isinstance(self.request_status, Mapping):
            raise TypeError("request_status must be a mapping.")
        copied = dict(self.request_status)
        for key, value in copied.items():
            _validate_non_empty(key, "request id")
            if value not in {"pending", "withdrawn", "acknowledged", "superseded", "not_applicable"}:
                raise ValueError("Unsupported request status.")
        object.__setattr__(self, "request_status", MappingProxyType(copied))


class ExecutionControl:
    """Per-run interruption control backed exclusively by EventStream state/history."""

    _EVENT_TYPES = frozenset({
        "cancellation_requested", "cancellation_withdrawn",
        "interruption_acknowledged", "timeout_occurred",
        "cancellation_no_longer_applicable", "control_closed",
    })

    def __init__(
        self, *, run_id: str, event_stream: EventStream, emitter: EventEmitter,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        _validate_non_empty(run_id, "run_id")
        if not isinstance(event_stream, EventStream):
            raise TypeError("event_stream must be an EventStream.")
        if not isinstance(emitter, EventEmitter):
            raise TypeError("emitter must be an EventEmitter.")
        if event_stream.run_id != run_id:
            raise ValueError("EventStream run_id does not match ExecutionControl.")
        if emitter.source != "execution_control":
            raise ValueError("emitter source must be execution_control.")
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable.")
        self._run_id = run_id
        self._event_stream = event_stream
        self._emitter = emitter
        self._clock = clock or _utc_now
        self._state_cell = event_stream.register_state_cell(
            owner="execution_control", emitter=emitter,
            initial_state=ExecutionControlState(),
        )

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def event_stream(self) -> EventStream:
        return self._event_stream

    @property
    def state(self) -> ControlState:
        return self._state_cell.read().state

    def _snapshot(self):
        snapshot = self._event_stream.snapshot()
        if snapshot.run_id != self._run_id:
            raise RuntimeError("ExecutionControl snapshot belongs to another run.")
        state = snapshot.states.get("execution_control")
        if not isinstance(state, ExecutionControlState):
            raise RuntimeError("ExecutionControl StateCell is missing from EventStream snapshot.")
        events = tuple(
            e for e in snapshot.events
            if e.source == "execution_control" and e.event_type in self._EVENT_TYPES
        )
        return snapshot, state, events

    @staticmethod
    def _event_metadata(event) -> Mapping[str, Any]:
        data = event.data
        if not isinstance(data, Mapping) or set(data) != {"_control", "payload"}:
            raise RuntimeError("Malformed canonical ExecutionControl event envelope.")
        metadata, payload = data["_control"], data["payload"]
        if not isinstance(metadata, Mapping) or set(metadata) != {
            "request_id", "cause", "timeout_scope", "deadline"
        } or not isinstance(payload, Mapping):
            raise RuntimeError("Malformed canonical ExecutionControl event metadata.")
        return metadata

    def _project_events(self, canonical_events) -> tuple[ControlEvent, ...]:
        projected = []
        for event in canonical_events:
            metadata = self._event_metadata(event)
            deadline = metadata["deadline"]
            projected.append(ControlEvent(
                run_id=event.run_id,
                sequence=event.sequence,
                timestamp=event.timestamp,
                event_type=event.event_type,
                request_id=metadata["request_id"],
                cause=metadata["cause"],
                timeout_scope=metadata["timeout_scope"],
                deadline=datetime.fromisoformat(deadline) if deadline is not None else None,
                data=event.data["payload"],
                _canonical_event=event,
            ))
        return tuple(projected)

    @property
    def events(self) -> tuple[ControlEvent, ...]:
        return self._project_events(self._snapshot()[2])

    def _draft(self, state: ExecutionControlState) -> _ExecutionControlDraft:
        draft = object.__new__(_ExecutionControlDraft)
        draft._run_id = self._run_id
        draft._clock = _utc_now
        draft._state = state.state
        draft._interruption_cause = state.interruption_cause
        draft._interruption_sequence = None
        draft._pending_request_id = state.pending_request_id
        draft._request_status = dict(state.request_status)
        draft._events = []
        draft._scope_closed = state.scope_closed
        return draft

    @staticmethod
    def _state_from_draft(draft: _ExecutionControlDraft, previous: ExecutionControlState) -> ExecutionControlState:
        interruption_deadline = previous.interruption_deadline
        timeout_scope = previous.timeout_scope
        if draft._interruption_cause == "timeout" and draft._state == "interrupted":
            for event in reversed(draft._events):
                if event.event_type == "timeout_occurred" and event.data.get("effective") == "True":
                    interruption_deadline = event.deadline
                    timeout_scope = event.timeout_scope
                    break
        return ExecutionControlState(
            state=draft._state,
            interruption_cause=draft._interruption_cause,
            pending_request_id=draft._pending_request_id,
            request_status=draft._request_status,
            scope_closed=draft._scope_closed,
            interruption_deadline=interruption_deadline,
            timeout_scope=timeout_scope,
        )

    @staticmethod
    def _specification(event: ControlEvent) -> EventSpecification:
        return EventSpecification(
            event_type=event.event_type,
            data={
                "_control": {
                    "request_id": event.request_id,
                    "cause": event.cause,
                    "timeout_scope": event.timeout_scope,
                    "deadline": event.deadline.isoformat() if event.deadline is not None else None,
                },
                "payload": dict(event.data),
            },
        )

    def _prepare(self, method: str, *args, **kwargs) -> tuple[PreparationResult, ControlResult | None, int | None]:
        _, state, _ = self._snapshot()
        draft = self._draft(state)
        outcome = getattr(draft, method)(*args, **kwargs)
        if not draft._events:
            if outcome.accepted and outcome.idempotent and outcome.reason is None:
                code = "idempotent_pending"
            else:
                code = outcome.reason or "no_transition"
            return PreparationResult(rejection_reason=code), outcome, None
        new_state = self._state_from_draft(draft, state)
        transition = PreparedTransition(
            state_cell=self._state_cell,
            expected_state=state,
            new_state=new_state,
            emitter=self._emitter,
            events=tuple(self._specification(event) for event in draft._events),
        )
        return PreparationResult(transition=transition), outcome, outcome.event_sequence

    def _apply(self, prepared, outcome, local_sequence) -> ControlResult:
        if prepared.transition is None:
            if outcome is not None:
                return ControlResult(
                    accepted=outcome.accepted, idempotent=outcome.idempotent,
                    reason=outcome.reason, state=self.state, event_sequence=None,
                )
            return ControlResult(False, False, prepared.rejection_reason, self.state)
        committed = self._event_stream.commit(prepared.transition)
        if not committed.committed:
            raise RuntimeError(f"ExecutionControl commit rejected: {committed.rejection_reason}.")
        index = (local_sequence or 1) - 1
        sequence = committed.events[index].sequence if 0 <= index < len(committed.events) else committed.events[-1].sequence
        return ControlResult(
            accepted=True, idempotent=False, reason=outcome.reason,
            state=prepared.transition.new_state.state, event_sequence=sequence,
        )

    def prepare_request_cancel(self, request_id: str) -> PreparationResult:
        return self._prepare("request_cancel", request_id)[0]

    def request_cancel(self, request_id: str) -> ControlResult:
        p, o, n = self._prepare("request_cancel", request_id)
        return self._apply(p, o, n)

    def prepare_withdraw_cancel(self, request_id: str) -> PreparationResult:
        return self._prepare("withdraw_cancel", request_id)[0]

    def withdraw_cancel(self, request_id: str) -> ControlResult:
        p, o, n = self._prepare("withdraw_cancel", request_id)
        return self._apply(p, o, n)

    def prepare_acknowledge_cancel(self, request_id: str) -> PreparationResult:
        return self._prepare("acknowledge_cancel", request_id)[0]

    def acknowledge_cancel(self, request_id: str) -> ControlResult:
        p, o, n = self._prepare("acknowledge_cancel", request_id)
        return self._apply(p, o, n)

    def prepare_acknowledge_timeout(self, *, scope: TimeoutScope, deadline: datetime) -> PreparationResult:
        return self._prepare("acknowledge_timeout", scope=scope, deadline=deadline)[0]

    def acknowledge_timeout(self, *, scope: TimeoutScope, deadline: datetime) -> ControlResult:
        p, o, n = self._prepare("acknowledge_timeout", scope=scope, deadline=deadline)
        return self._apply(p, o, n)

    def prepare_close(self) -> PreparationResult:
        return self._prepare("close")[0]

    def close(self) -> ControlResult:
        p, o, n = self._prepare("close")
        return self._apply(p, o, n)

    def view(self) -> ExecutionControlView:
        snapshot, state, events = self._snapshot()
        if state.scope_closed or state.state == "closed":
            scope: WorkScope = "closed"
        elif state.state == "interrupted":
            scope = "post_interruption_follow_up"
        else:
            scope = "plan_execution"
        interruption_event = next((
            event for event in events
            if event.event_type == "interruption_acknowledged"
            or (
                event.event_type == "timeout_occurred"
                and event.data["payload"].get("effective") == "True"
            )
        ), None)
        remaining = None
        if state.interruption_deadline is not None:
            now = self._clock()
            _validate_timestamp(now, "clock timestamp")
            remaining = max(0.0, (state.interruption_deadline - now).total_seconds())
        return ExecutionControlView(
            run_id=self._run_id,
            state=state.state,
            interruption_cause=state.interruption_cause,
            interruption_sequence=interruption_event.sequence if interruption_event else None,
            pending_request_id=state.pending_request_id,
            scope=scope,
            remaining_time_seconds=remaining,
        )
