"""Execution-level coordination of prepared per-run state transitions."""

from __future__ import annotations

from datetime import datetime

from coordinator.follow_up import FollowUpResolution
from coordinator.event_stream import CommitResult, EventStream, PreparedTransition
from coordinator.execution_control import ExecutionControl
from coordinator.execution_record import ExecutionRecord, ExecutionStatus
from coordinator.pending_work import detect_pending_work


class Executor:
    """Own the atomic publication boundary for one record/control pair.

    This initial implementation deliberately does not perform plan progression
    or invoke collaborators. It joins already-prepared domain transitions and
    submits them in a deterministic order to the run's EventStream.
    """

    def __init__(
        self,
        *,
        execution_record: ExecutionRecord,
        execution_control: ExecutionControl,
        event_stream: EventStream,
    ) -> None:
        if not isinstance(execution_record, ExecutionRecord):
            raise TypeError("execution_record must be an ExecutionRecord.")
        if not isinstance(execution_control, ExecutionControl):
            raise TypeError("execution_control must be an ExecutionControl.")
        if not isinstance(event_stream, EventStream):
            raise TypeError("event_stream must be an EventStream.")
        if execution_record.event_stream is not event_stream:
            raise ValueError("ExecutionRecord must belong to the supplied EventStream.")
        if execution_control.event_stream is not event_stream:
            raise ValueError("ExecutionControl must belong to the supplied EventStream.")
        if execution_record.run_id != execution_control.run_id or execution_record.run_id != event_stream.run_id:
            raise ValueError("Executor components must belong to the same run.")

        self._execution_record = execution_record
        self._execution_control = execution_control
        self._event_stream = event_stream

    def begin_follow_up(self, *, started_at: datetime, deadline: datetime) -> CommitResult:
        """Atomically start follow-up only when pending work exists in one coherent snapshot."""
        snapshot = self._event_stream.snapshot()
        pending = detect_pending_work(self._execution_control.snapshot(snapshot), self._execution_record.view(snapshot))
        if pending.is_empty:
            return CommitResult(False, rejection_reason="no_pending_work")
        record_preparation = self._execution_record.prepare_set_follow_up_window(
            started_at=started_at, deadline=deadline,
        )
        record_transition = record_preparation.transition
        if record_transition is None:
            return CommitResult(False, rejection_reason=record_preparation.rejection_reason)
        control_preparation = self._execution_control.prepare_start_follow_up(
            started_at=started_at, deadline=deadline,
        )
        control_transition = control_preparation.transition
        if control_transition is None:
            return CommitResult(False, rejection_reason=control_preparation.rejection_reason)
        if (record_transition.expected_state is not snapshot.states.get("execution_record")
                or control_transition.expected_state is not snapshot.states.get("execution_control")):
            return CommitResult(False, rejection_reason="stale_state")
        return self.commit_prepared(record_transition=record_transition, control_transition=control_transition)

    def finalize_follow_up(
        self, *, status: ExecutionStatus, timestamp: datetime,
    ) -> CommitResult:
        """Resolve expired obligations (if any) and atomically close record, control, and stream."""
        snapshot = self._event_stream.snapshot()
        if snapshot.closed:
            return CommitResult(False, rejection_reason="stream_closed")
        control_snapshot = self._execution_control.snapshot(snapshot)
        record_view = self._execution_record.view(snapshot)
        control_state = control_snapshot.state
        if control_state.state != "interrupted" or control_state.scope_closed:
            return CommitResult(False, rejection_reason="follow_up_not_active")
        if (
            control_state.follow_up_started_at is None
            or control_state.follow_up_deadline is None
            or record_view.follow_up_started_at != control_state.follow_up_started_at
            or record_view.follow_up_deadline != control_state.follow_up_deadline
        ):
            return CommitResult(False, rejection_reason="follow_up_window_mismatch")
        if record_view.finished_at is not None:
            return CommitResult(False, rejection_reason="execution_record_closed")
        if not isinstance(timestamp, datetime) or timestamp.tzinfo is None or timestamp.utcoffset() is None:
            return CommitResult(False, rejection_reason="invalid_timestamp")
        if timestamp < control_state.follow_up_started_at:
            return CommitResult(False, rejection_reason="invalid_timestamp")

        pending = detect_pending_work(control_snapshot, record_view)
        expired = timestamp >= control_state.follow_up_deadline
        if pending.items and not expired:
            return CommitResult(False, rejection_reason="follow_up_work_pending")

        resolutions = tuple(
            FollowUpResolution(
                category=item.category,
                plan_operation_id=item.plan_operation_id,
                work_kind=item.work_kind,
                status={"readiness": "unknown", "execution": "indeterminate",
                        "verification": "not_verifiable"}[item.category],
                finalized_at=timestamp,
                admission_id=item.admission_id,
                work_id=item.work_id,
            )
            for item in pending.items
        )
        record_preparation = self._execution_record.prepare_finalize_follow_up(
            resolutions, status, timestamp=timestamp,
        )
        if record_preparation.transition is None:
            return CommitResult(False, rejection_reason=record_preparation.rejection_reason)
        control_preparation = self._execution_control.prepare_finalize_follow_up(timestamp=timestamp)
        if control_preparation.transition is None:
            return CommitResult(False, rejection_reason=control_preparation.rejection_reason)

        record_transition = record_preparation.transition
        control_transition = control_preparation.transition
        if (
            record_transition.expected_state is not snapshot.states.get("execution_record")
            or control_transition.expected_state is not snapshot.states.get("execution_control")
        ):
            return CommitResult(False, rejection_reason="stale_state")
        return self._event_stream.commit_and_close(record_transition, control_transition)

    def commit_prepared(
        self,
        *,
        record_transition: PreparedTransition,
        control_transition: PreparedTransition,
    ) -> CommitResult:
        """Atomically commit one prepared transition from each state owner.

        Record events precede control events in canonical sequence order.
        EventStream remains responsible for validation, stale-state detection,
        sequence assignment, and all-or-nothing publication.
        """
        if not isinstance(record_transition, PreparedTransition):
            raise TypeError("record_transition must be a PreparedTransition.")
        if not isinstance(control_transition, PreparedTransition):
            raise TypeError("control_transition must be a PreparedTransition.")
        if record_transition.state_cell is not self._execution_record._state_cell:
            raise ValueError("record_transition does not target this Executor's ExecutionRecord.")
        if control_transition.state_cell is not self._execution_control._state_cell:
            raise ValueError("control_transition does not target this Executor's ExecutionControl.")

        return self._event_stream.commit(record_transition, control_transition)
