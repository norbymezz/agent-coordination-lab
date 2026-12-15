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
WorkScope = Literal["plan_execution", "interrupted", "post_interruption_follow_up", "closed"]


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


WorkKind = Literal[
    "authorization_evaluation", "condition_evaluation", "availability_probe",
    "consent", "invocation", "verification",
]


@dataclass(frozen=True, slots=True)
class WorkAdmission:
    """Immutable ledger entry for one admitted unit of work."""

    admission_id: str
    work_id: str
    work_kind: str
    stage_admission_id: str | None
    plan_operation_id: str
    status: Literal["admitted", "started", "completed"] = "admitted"
    follow_up: bool = False
    _permit_token: object = field(default_factory=object, repr=False, compare=False)

    def __post_init__(self) -> None:
        _validate_non_empty(self.admission_id, "admission_id")
        _validate_non_empty(self.work_id, "work_id")
        _validate_non_empty(self.plan_operation_id, "plan_operation_id")
        if self.stage_admission_id is not None:
            _validate_non_empty(self.stage_admission_id, "stage_admission_id")
        if self.work_kind != "stage" and self.work_kind not in {
            "authorization_evaluation", "condition_evaluation", "availability_probe",
            "consent", "invocation", "verification",
        }:
            raise ValueError("Unsupported work kind.")
        if self.status not in {"admitted", "started", "completed"}:
            raise ValueError("Unsupported work-admission status.")
        if not isinstance(self.follow_up, bool):
            raise TypeError("follow_up must be a bool.")
        if self.work_kind == "stage" and self.stage_admission_id is not None:
            raise ValueError("A stage admission cannot have a parent stage.")
        if self.follow_up:
            if self.work_kind != "verification" or self.stage_admission_id is not None:
                raise ValueError("Follow-up admissions must be standalone verification work.")
        elif self.work_kind != "stage" and self.stage_admission_id is None:
            raise ValueError("Child work must identify its parent stage admission.")


@dataclass(frozen=True, slots=True)
class WorkPermit:
    """Immutable, run-scoped proof of one committed work admission."""

    run_id: str
    admission_id: str
    work_id: str
    work_kind: str
    stage_admission_id: str | None
    plan_operation_id: str
    admission_sequence: int
    _token: object = field(repr=False, compare=False)
    follow_up: bool = False

    def __post_init__(self) -> None:
        for name in ("run_id", "admission_id", "work_id", "plan_operation_id"):
            _validate_non_empty(getattr(self, name), name)
        if self.stage_admission_id is not None:
            _validate_non_empty(self.stage_admission_id, "stage_admission_id")
        if not isinstance(self.follow_up, bool):
            raise TypeError("follow_up must be a bool.")
        if self.follow_up and (self.work_kind != "verification" or self.stage_admission_id is not None):
            raise ValueError("Follow-up permits must identify standalone verification work.")
        if not isinstance(self.admission_sequence, int) or self.admission_sequence < 1:
            raise ValueError("admission_sequence must be a positive integer.")


@dataclass(frozen=True, slots=True)
class WorkAdmissionResult:
    """Result of an admission or completion request."""

    accepted: bool
    reason: str | None = None
    permit: WorkPermit | None = None
    event_sequence: int | None = None
    idempotent: bool = False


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
        self._admissions: dict[str, WorkAdmission] = {}
        self._events: list[ControlEvent] = []
        self._follow_up_started_at: datetime | None = None
        self._follow_up_deadline: datetime | None = None
        self._scope_closed = False

    @property
    def state(self) -> ControlState:
        return self._state

    @property
    def events(self) -> tuple[ControlEvent, ...]:
        return tuple(self._events)

    def admit_stage(self, admission_id: str, work_id: str, plan_operation_id: str) -> ControlResult:
        _validate_non_empty(admission_id, "admission_id")
        _validate_non_empty(work_id, "work_id")
        _validate_non_empty(plan_operation_id, "plan_operation_id")
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, reason="already_closed")
        if self._state == "interrupted":
            return self._result(accepted=False, reason="already_interrupted")
        if self._state == "cancellation_pending":
            return self._result(accepted=False, reason="cancellation_pending")
        if admission_id in self._admissions or any(a.work_id == work_id for a in self._admissions.values()):
            return self._result(accepted=False, reason="duplicate_work")
        if any(a.work_kind == "stage" and a.status != "completed" for a in self._admissions.values()):
            return self._result(accepted=False, reason="stage_already_active")
        self._admissions[admission_id] = WorkAdmission(
            admission_id, work_id, "stage", None, plan_operation_id,
        )
        event = self._append_event(
            "plan_stage_admitted",
            data={"admission_id": admission_id, "work_id": work_id,
                  "plan_operation_id": plan_operation_id},
        )
        return self._result(accepted=True, event_sequence=event.sequence)

    def admit_child_work(
        self, admission_id: str, work_id: str, work_kind: WorkKind,
        stage_admission_id: str, plan_operation_id: str,
    ) -> ControlResult:
        _validate_non_empty(admission_id, "admission_id")
        _validate_non_empty(work_id, "work_id")
        _validate_non_empty(stage_admission_id, "stage_admission_id")
        _validate_non_empty(plan_operation_id, "plan_operation_id")
        if work_kind not in {
            "authorization_evaluation", "condition_evaluation", "availability_probe",
            "consent", "invocation", "verification",
        }:
            raise ValueError("Unsupported child work kind.")
        if self._scope_closed or self._state in {"interrupted", "closed"}:
            return self._result(accepted=False, reason="work_scope_not_permitted")
        if admission_id in self._admissions or any(a.work_id == work_id for a in self._admissions.values()):
            return self._result(accepted=False, reason="duplicate_work")
        stage = self._admissions.get(stage_admission_id)
        if stage is None or stage.work_kind != "stage" or stage.status == "completed":
            return self._result(accepted=False, reason="stage_not_active")
        if stage.plan_operation_id != plan_operation_id:
            return self._result(accepted=False, reason="stage_operation_mismatch")
        self._admissions[admission_id] = WorkAdmission(
            admission_id, work_id, work_kind, stage_admission_id, plan_operation_id,
        )
        event = self._append_event(
            "child_work_admitted",
            data={"admission_id": admission_id, "work_id": work_id,
                  "work_kind": work_kind, "stage_admission_id": stage_admission_id,
                  "plan_operation_id": plan_operation_id},
        )
        return self._result(accepted=True, event_sequence=event.sequence)

    def admit_follow_up_verification(
        self, admission_id: str, work_id: str, plan_operation_id: str,
    ) -> ControlResult:
        _validate_non_empty(admission_id, "admission_id")
        _validate_non_empty(work_id, "work_id")
        _validate_non_empty(plan_operation_id, "plan_operation_id")
        if self._state != "interrupted" or self._scope_closed or self._follow_up_started_at is None:
            return self._result(accepted=False, reason="follow_up_not_active")
        now = self._clock()
        _validate_timestamp(now, "clock timestamp")
        if now >= self._follow_up_deadline:
            return self._result(accepted=False, reason="follow_up_deadline_expired")
        if admission_id in self._admissions or any(a.work_id == work_id for a in self._admissions.values()):
            return self._result(accepted=False, reason="duplicate_work")
        operation_verifications = [
            item for item in self._admissions.values()
            if item.plan_operation_id == plan_operation_id
            and item.work_kind == "verification"
        ]
        # A follow-up verification is a one-shot obligation. Its completed
        # admission remains authoritative even before the evaluator records
        # the resulting verdict, so it must never be admitted a second time.
        if any(item.follow_up for item in operation_verifications):
            return self._result(accepted=False, reason="follow_up_verification_already_admitted")
        existing = [item for item in operation_verifications if item.status != "completed"]
        if any(item.status == "started" for item in existing):
            return self._result(accepted=False, reason="verification_already_started")
        for item in existing:
            self._admissions[item.admission_id] = WorkAdmission(
                item.admission_id, item.work_id, item.work_kind, item.stage_admission_id,
                item.plan_operation_id, "completed", item.follow_up,
                _permit_token=item._permit_token,
            )
            self._append_event(
                "work_admission_superseded",
                data={"admission_id": item.admission_id, "work_id": item.work_id,
                      "reason": "follow_up_verification_replaced_unstarted_admission"},
            )
        admission = WorkAdmission(
            admission_id, work_id, "verification", None, plan_operation_id,
            follow_up=True,
        )
        self._admissions[admission_id] = admission
        event = self._append_event(
            "follow_up_verification_admitted",
            data={"admission_id": admission_id, "work_id": work_id,
                  "work_kind": "verification", "plan_operation_id": plan_operation_id},
        )
        return self._result(accepted=True, event_sequence=event.sequence)

    def start_work(self, permit: WorkPermit) -> ControlResult:
        if not isinstance(permit, WorkPermit):
            raise TypeError("permit must be a WorkPermit.")
        if permit.run_id != self._run_id:
            return self._result(accepted=False, reason="wrong_run")
        admission = self._admissions.get(permit.admission_id)
        if admission is None or (
            admission.work_id != permit.work_id
            or admission.work_kind != permit.work_kind
            or admission.stage_admission_id != permit.stage_admission_id
            or admission.plan_operation_id != permit.plan_operation_id
            or admission._permit_token is not permit._token
            or admission.follow_up != permit.follow_up
        ):
            return self._result(accepted=False, reason="invalid_permit")
        if admission.status == "started":
            return self._result(accepted=False, idempotent=True, reason="already_started")
        if admission.status == "completed":
            return self._result(accepted=False, reason="already_completed")
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, reason="work_scope_not_permitted")
        if self._state == "interrupted":
            if not admission.follow_up or self._follow_up_deadline is None:
                return self._result(accepted=False, reason="work_scope_not_permitted")
            now = self._clock()
            _validate_timestamp(now, "clock timestamp")
            if now >= self._follow_up_deadline:
                return self._result(accepted=False, reason="follow_up_deadline_expired")
        self._admissions[admission.admission_id] = WorkAdmission(
            admission.admission_id, admission.work_id, admission.work_kind,
            admission.stage_admission_id, admission.plan_operation_id, "started",
            admission.follow_up, _permit_token=admission._permit_token,
        )
        event = self._append_event(
            "work_started",
            data={"admission_id": admission.admission_id, "work_id": admission.work_id,
                  "work_kind": admission.work_kind},
        )
        return self._result(accepted=True, event_sequence=event.sequence)

    def complete_admission(self, permit: WorkPermit) -> ControlResult:
        if not isinstance(permit, WorkPermit):
            raise TypeError("permit must be a WorkPermit.")
        if permit.run_id != self._run_id:
            return self._result(accepted=False, reason="wrong_run")
        admission = self._admissions.get(permit.admission_id)
        if admission is None or (
            admission.work_id != permit.work_id
            or admission.work_kind != permit.work_kind
            or admission.stage_admission_id != permit.stage_admission_id
            or admission.plan_operation_id != permit.plan_operation_id
        ):
            return self._result(accepted=False, reason="invalid_permit")
        if admission.status == "completed":
            return self._result(accepted=False, idempotent=True, reason="already_completed")
        if admission.work_kind == "stage" and any(
            child.stage_admission_id == admission.admission_id and child.status != "completed"
            for child in self._admissions.values()
        ):
            return self._result(accepted=False, reason="stage_has_pending_children")
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, reason="already_closed")
        self._admissions[admission.admission_id] = WorkAdmission(
            admission.admission_id, admission.work_id, admission.work_kind,
            admission.stage_admission_id, admission.plan_operation_id, "completed",
            admission.follow_up, _permit_token=admission._permit_token,
        )
        event = self._append_event(
            "work_admission_completed",
            data={"admission_id": admission.admission_id, "work_id": admission.work_id},
        )
        return self._result(accepted=True, event_sequence=event.sequence)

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

    def start_follow_up(self, *, started_at: datetime, deadline: datetime) -> ControlResult:
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, reason="already_closed")
        if self._state != "interrupted":
            return self._result(accepted=False, reason="interruption_not_acknowledged")
        _validate_timestamp(started_at, "follow_up_started_at")
        _validate_timestamp(deadline, "follow_up_deadline")
        if deadline <= started_at:
            raise ValueError("follow-up deadline must be later than its start.")
        if self._follow_up_started_at is not None:
            return self._result(accepted=False, reason="follow_up_already_started")
        self._follow_up_started_at, self._follow_up_deadline = started_at, deadline
        event = self._append_event("follow_up_scope_started", deadline=deadline, data={"started_at": started_at.isoformat()})
        return self._result(accepted=True, event_sequence=event.sequence)

    def finalize_follow_up(self, *, timestamp: datetime) -> ControlResult:
        """Finalize every remaining admission and close the follow-up scope."""
        _validate_timestamp(timestamp, "timestamp")
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, idempotent=True, reason="already_closed")
        if self._state != "interrupted" or self._follow_up_started_at is None:
            return self._result(accepted=False, reason="follow_up_not_active")
        if timestamp < self._follow_up_started_at:
            return self._result(accepted=False, reason="invalid_follow_up_timestamp")
        reason = "follow_up_deadline_expired" if timestamp >= self._follow_up_deadline else "follow_up_closed"
        for admission in tuple(self._admissions.values()):
            if admission.status == "completed":
                continue
            self._admissions[admission.admission_id] = WorkAdmission(
                admission.admission_id, admission.work_id, admission.work_kind,
                admission.stage_admission_id, admission.plan_operation_id, "completed",
                admission.follow_up, _permit_token=admission._permit_token,
            )
            self._append_event(
                "work_admission_finalized",
                data={"admission_id": admission.admission_id, "work_id": admission.work_id,
                      "reason": reason},
            )
        return self.close()

    def finalize_interrupted(self, *, timestamp: datetime) -> ControlResult:
        """Resolve outstanding admissions without opening a Follow-up window."""
        _validate_timestamp(timestamp, "timestamp")
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, idempotent=True, reason="already_closed")
        if self._state != "interrupted" or self._follow_up_started_at is not None:
            return self._result(accepted=False, reason="interrupted_without_follow_up_not_applicable")
        for admission in tuple(self._admissions.values()):
            if admission.status == "completed":
                continue
            self._admissions[admission.admission_id] = WorkAdmission(
                admission.admission_id, admission.work_id, admission.work_kind,
                admission.stage_admission_id, admission.plan_operation_id, "completed",
                admission.follow_up, _permit_token=admission._permit_token,
            )
            self._append_event(
                "work_admission_finalized",
                data={"admission_id": admission.admission_id, "work_id": admission.work_id,
                      "reason": "interrupted_without_follow_up"},
            )
        return self.close()

    def close(self) -> ControlResult:
        if self._scope_closed or self._state == "closed":
            return self._result(accepted=False, idempotent=True, reason="already_closed")
        if any(admission.status != "completed" for admission in self._admissions.values()):
            return self._result(accepted=False, reason="pending_admissions")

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
            scope = "post_interruption_follow_up" if self._follow_up_started_at is not None else "interrupted"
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
    admissions: Mapping[str, WorkAdmission] = field(default_factory=dict)
    follow_up_started_at: datetime | None = None
    follow_up_deadline: datetime | None = None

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
        if (self.follow_up_started_at is None) != (self.follow_up_deadline is None):
            raise ValueError("Follow-up start and deadline must be set together.")
        if self.follow_up_started_at is not None:
            _validate_timestamp(self.follow_up_started_at, "follow_up_started_at")
            _validate_timestamp(self.follow_up_deadline, "follow_up_deadline")
            if self.follow_up_deadline <= self.follow_up_started_at:
                raise ValueError("Follow-up deadline must be later than its start.")
            if self.interruption_cause is None:
                raise ValueError("Follow-up requires an acknowledged interruption.")
        if not isinstance(self.request_status, Mapping):
            raise TypeError("request_status must be a mapping.")
        copied = dict(self.request_status)
        for key, value in copied.items():
            _validate_non_empty(key, "request id")
            if value not in {"pending", "withdrawn", "acknowledged", "superseded", "not_applicable"}:
                raise ValueError("Unsupported request status.")
        object.__setattr__(self, "request_status", MappingProxyType(copied))
        if not isinstance(self.admissions, Mapping):
            raise TypeError("admissions must be a mapping.")
        admissions = dict(self.admissions)
        for admission_id, admission in admissions.items():
            _validate_non_empty(admission_id, "admission id")
            if not isinstance(admission, WorkAdmission) or admission.admission_id != admission_id:
                raise ValueError("admissions must map identifiers to matching WorkAdmission values.")
        if len({admission.work_id for admission in admissions.values()}) != len(admissions):
            raise ValueError("work_id values must be unique within an execution.")
        object.__setattr__(self, "admissions", MappingProxyType(admissions))


@dataclass(frozen=True, slots=True)
class ExecutionControlSnapshot:
    """Coherent immutable control state and event history for one run."""

    run_id: str
    state: ExecutionControlState
    events: tuple[ControlEvent, ...]

    def __post_init__(self) -> None:
        _validate_non_empty(self.run_id, "run_id")
        if not isinstance(self.state, ExecutionControlState):
            raise TypeError("state must be an ExecutionControlState.")
        if not isinstance(self.events, tuple) or any(
            not isinstance(event, ControlEvent) or event.run_id != self.run_id
            for event in self.events
        ):
            raise TypeError("events must be a tuple of ControlEvent values for this run.")


class ExecutionControl:
    """Per-run interruption control backed exclusively by EventStream state/history."""

    _EVENT_TYPES = frozenset({
        "cancellation_requested", "cancellation_withdrawn",
        "interruption_acknowledged", "timeout_occurred",
        "cancellation_no_longer_applicable", "control_closed", "follow_up_scope_started",
        "plan_stage_admitted", "child_work_admitted", "work_started", "work_admission_completed",
        "follow_up_verification_admitted", "work_admission_superseded",
        "work_admission_finalized",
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

    def _snapshot(self, stream_snapshot=None):
        snapshot = stream_snapshot or self._event_stream.snapshot()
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

    def snapshot(self, stream_snapshot=None) -> ExecutionControlSnapshot:
        """Return admissions and canonical events from one supplied or fresh stream snapshot."""
        _, state, events = self._snapshot(stream_snapshot)
        return ExecutionControlSnapshot(
            run_id=self._run_id,
            state=state,
            events=self._project_events(events),
        )


    def _draft(self, state: ExecutionControlState) -> _ExecutionControlDraft:
        draft = object.__new__(_ExecutionControlDraft)
        draft._run_id = self._run_id
        draft._clock = self._clock
        draft._state = state.state
        draft._interruption_cause = state.interruption_cause
        draft._interruption_sequence = None
        draft._pending_request_id = state.pending_request_id
        draft._request_status = dict(state.request_status)
        draft._admissions = dict(state.admissions)
        draft._events = []
        draft._follow_up_started_at = state.follow_up_started_at
        draft._follow_up_deadline = state.follow_up_deadline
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
            admissions=draft._admissions,
            follow_up_started_at=draft._follow_up_started_at,
            follow_up_deadline=draft._follow_up_deadline,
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

    @property
    def admissions(self) -> Mapping[str, WorkAdmission]:
        return self._snapshot()[1].admissions

    def _admission_result(self, outcome: ControlResult, *, admission_id: str | None = None,
                          work_id: str | None = None, work_kind: str | None = None,
                          stage_admission_id: str | None = None,
                          plan_operation_id: str | None = None) -> WorkAdmissionResult:
        if not outcome.accepted or admission_id is None:
            return WorkAdmissionResult(False, outcome.reason, event_sequence=outcome.event_sequence)
        admission = self._snapshot()[1].admissions[admission_id]
        permit = WorkPermit(
            run_id=self._run_id, admission_id=admission_id, work_id=work_id,
            work_kind=work_kind, stage_admission_id=stage_admission_id,
            plan_operation_id=plan_operation_id, admission_sequence=outcome.event_sequence,
            _token=admission._permit_token, follow_up=admission.follow_up,
        )
        return WorkAdmissionResult(True, permit=permit, event_sequence=outcome.event_sequence)

    def prepare_finalize_follow_up(self, *, timestamp: datetime) -> PreparationResult:
        return self._prepare("finalize_follow_up", timestamp=timestamp)[0]

    def prepare_finalize_interrupted(self, *, timestamp: datetime) -> PreparationResult:
        return self._prepare("finalize_interrupted", timestamp=timestamp)[0]

    def prepare_start_follow_up(self, *, started_at: datetime, deadline: datetime) -> PreparationResult:
        return self._prepare("start_follow_up", started_at=started_at, deadline=deadline)[0]

    def prepare_stage_admission(self, *, admission_id: str, work_id: str,
                                plan_operation_id: str) -> PreparationResult:
        return self._prepare("admit_stage", admission_id, work_id, plan_operation_id)[0]

    def admit_stage(self, *, admission_id: str, work_id: str,
                    plan_operation_id: str) -> WorkAdmissionResult:
        p, o, n = self._prepare("admit_stage", admission_id, work_id, plan_operation_id)
        result = self._apply(p, o, n)
        return self._admission_result(result, admission_id=admission_id, work_id=work_id,
                                      work_kind="stage", plan_operation_id=plan_operation_id)

    def prepare_child_work_admission(self, *, admission_id: str, work_id: str,
                                     work_kind: WorkKind, stage_admission_id: str,
                                     plan_operation_id: str) -> PreparationResult:
        return self._prepare("admit_child_work", admission_id, work_id, work_kind,
                             stage_admission_id, plan_operation_id)[0]

    def admit_child_work(self, *, admission_id: str, work_id: str, work_kind: WorkKind,
                         stage_admission_id: str, plan_operation_id: str) -> WorkAdmissionResult:
        p, o, n = self._prepare("admit_child_work", admission_id, work_id, work_kind,
                                stage_admission_id, plan_operation_id)
        result = self._apply(p, o, n)
        return self._admission_result(result, admission_id=admission_id, work_id=work_id,
                                      work_kind=work_kind, stage_admission_id=stage_admission_id,
                                      plan_operation_id=plan_operation_id)

    def _permit_validation_reason(self, permit: WorkPermit) -> str | None:
        if not isinstance(permit, WorkPermit):
            raise TypeError("permit must be a WorkPermit.")
        if permit.run_id != self._run_id:
            return "wrong_run"
        snapshot, state, _ = self._snapshot()
        admission = state.admissions.get(permit.admission_id)
        if admission is None or (
            admission.work_id != permit.work_id
            or admission.work_kind != permit.work_kind
            or admission.stage_admission_id != permit.stage_admission_id
            or admission.plan_operation_id != permit.plan_operation_id
            or admission._permit_token is not permit._token
            or admission.follow_up != permit.follow_up
        ):
            return "invalid_permit"
        event_type = (
            "plan_stage_admitted" if admission.work_kind == "stage"
            else "follow_up_verification_admitted" if admission.follow_up
            else "child_work_admitted"
        )
        canonical = next((
            event for event in snapshot.events
            if event.source == "execution_control"
            and event.event_type == event_type
            and event.data.get("payload", {}).get("admission_id") == permit.admission_id
        ), None)
        if canonical is None or canonical.sequence != permit.admission_sequence:
            return "invalid_permit"
        return None

    def prepare_work_start(self, permit: WorkPermit) -> PreparationResult:
        reason = self._permit_validation_reason(permit)
        if reason is not None:
            return PreparationResult(rejection_reason=reason)
        return self._prepare("start_work", permit)[0]

    def start_work(self, permit: WorkPermit) -> WorkAdmissionResult:
        reason = self._permit_validation_reason(permit)
        if reason is not None:
            return WorkAdmissionResult(False, reason)
        p, o, n = self._prepare("start_work", permit)
        result = self._apply(p, o, n)
        return WorkAdmissionResult(
            result.accepted, result.reason,
            event_sequence=result.event_sequence, idempotent=result.idempotent,
        )

    def prepare_admission_completion(self, permit: WorkPermit) -> PreparationResult:
        reason = self._permit_validation_reason(permit)
        if reason is not None:
            return PreparationResult(rejection_reason=reason)
        return self._prepare("complete_admission", permit)[0]

    def complete_admission(self, permit: WorkPermit) -> WorkAdmissionResult:
        reason = self._permit_validation_reason(permit)
        if reason is not None:
            return WorkAdmissionResult(False, reason)
        p, o, n = self._prepare("complete_admission", permit)
        result = self._apply(p, o, n)
        return WorkAdmissionResult(result.accepted, result.reason, event_sequence=result.event_sequence)

    def pre_interruption_dispatch_operations(self) -> tuple[str, ...]:
        """Return operation identities with invocation admissions before interruption.

        This reports admission provenance only. ExecutionRecord remains authoritative
        for whether dispatch began and could have produced effects.
        """
        snapshot, state, events = self._snapshot()
        if state.state != "interrupted" or state.scope_closed:
            return ()
        interruption = next((
            event.sequence for event in events
            if event.event_type == "interruption_acknowledged"
            or (event.event_type == "timeout_occurred"
                and event.data.get("effective") == "True")
        ), None)
        if interruption is None:
            return ()
        admitted = []
        for admission in state.admissions.values():
            if admission.work_kind != "invocation":
                continue
            canonical = next((
                event for event in snapshot.events
                if event.source == "execution_control"
                and event.event_type == "child_work_admitted"
                and event.data.get("payload", {}).get("admission_id") == admission.admission_id
            ), None)
            if canonical is not None and canonical.sequence < interruption:
                admitted.append((canonical.sequence, admission.plan_operation_id))
        return tuple(dict.fromkeys(operation_id for _, operation_id in sorted(admitted)))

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
            scope = (
                "post_interruption_follow_up"
                if state.follow_up_started_at is not None
                else "interrupted"
            )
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
