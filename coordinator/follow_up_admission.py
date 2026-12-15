"""Restricted admission capability for post-interruption verification."""

from __future__ import annotations

from coordinator.event_stream import PreparedTransition
from coordinator.execution_control import (
    ControlResult,
    ExecutionControl,
    WorkAdmissionResult,
    WorkPermit,
)
from coordinator.execution_record import ExecutionRecord


_TOKEN = object()
_TERMINAL_OPERATION_STATUSES = frozenset({"succeeded", "failed", "indeterminate"})


class FollowUpAdmissionGate:
    """Capability limited to verification of eligible pre-interruption dispatches."""

    __slots__ = ("__control", "__record", "__sealed")

    def __init_subclass__(cls, **kwargs):
        raise TypeError("FollowUpAdmissionGate cannot be subclassed.")

    def __setattr__(self, name, value):
        if getattr(self, "_FollowUpAdmissionGate__sealed", False):
            raise AttributeError("FollowUpAdmissionGate capabilities are immutable.")
        object.__setattr__(self, name, value)

    def __init__(self, control: ExecutionControl, record: ExecutionRecord, *, _token: object):
        if _token is not _TOKEN:
            raise TypeError("FollowUpAdmissionGate instances must be created by the factory.")
        if not isinstance(control, ExecutionControl) or not isinstance(record, ExecutionRecord):
            raise TypeError("control and record must be ExecutionControl and ExecutionRecord instances.")
        if control.run_id != record.run_id or control.event_stream is not record.event_stream:
            raise ValueError("Control and record must belong to the same execution stream.")
        self.__control = control
        self.__record = record
        self.__sealed = True

    def admit_verification(
        self, *, admission_id: str, work_id: str, plan_operation_id: str,
    ) -> WorkAdmissionResult:
        """Admit verification only after a pre-interruption dispatch has a terminal outcome."""
        snapshot = self.__control.event_stream.snapshot()
        control = self.__control.snapshot(snapshot)
        record = self.__record.view(snapshot)
        state = control.state
        if state.state != "interrupted" or state.scope_closed:
            return WorkAdmissionResult(False, "follow_up_not_active")
        if state.follow_up_started_at is None or state.follow_up_deadline is None:
            return WorkAdmissionResult(False, "follow_up_not_active")
        if record.finished_at is not None:
            return WorkAdmissionResult(False, "execution_record_closed")
        if (
            record.follow_up_started_at != state.follow_up_started_at
            or record.follow_up_deadline != state.follow_up_deadline
        ):
            return WorkAdmissionResult(False, "follow_up_window_mismatch")

        operation = next(
            (item for item in record.operation_results if item.plan_operation_id == plan_operation_id),
            None,
        )
        if operation is None or operation.execution_status not in _TERMINAL_OPERATION_STATUSES:
            return WorkAdmissionResult(False, "operation_outcome_not_terminal")
        if any(item.plan_operation_id == plan_operation_id for item in record.verification_results):
            return WorkAdmissionResult(False, "verification_already_recorded")

        interruption_sequence = next((
            event.sequence for event in control.events
            if event.event_type == "interruption_acknowledged"
            or (event.event_type == "timeout_occurred" and event.data.get("effective") == "True")
        ), None)
        if interruption_sequence is None:
            return WorkAdmissionResult(False, "interruption_not_acknowledged")

        pre_interruption_invocations: set[str] = set()
        pre_interruption_starts: set[str] = set()
        for event in control.events:
            if event.sequence >= interruption_sequence:
                continue
            if event.event_type == "child_work_admitted":
                if (
                    event.data.get("work_kind") == "invocation"
                    and event.data.get("plan_operation_id") == plan_operation_id
                ):
                    event_admission_id = event.data.get("admission_id")
                    admission = state.admissions.get(event_admission_id)
                    if admission is not None and admission.work_kind == "invocation":
                        pre_interruption_invocations.add(event_admission_id)
            elif event.event_type == "work_started":
                started_admission_id = event.data.get("admission_id")
                admission = state.admissions.get(started_admission_id)
                if (
                    started_admission_id in pre_interruption_invocations
                    and admission is not None
                    and event.data.get("work_id") == admission.work_id
                    and event.data.get("work_kind") == "invocation"
                ):
                    pre_interruption_starts.add(started_admission_id)
        if not pre_interruption_starts:
            return WorkAdmissionResult(False, "operation_not_dispatched_before_interruption")

        prepared, outcome, local_sequence = self.__control._prepare(
            "admit_follow_up_verification", admission_id, work_id, plan_operation_id,
        )
        if prepared.transition is None:
            return WorkAdmissionResult(False, outcome.reason if outcome else prepared.rejection_reason)
        if prepared.transition.expected_state is not state:
            return WorkAdmissionResult(False, "stale_state")

        # Include a no-op record transition so the record snapshot used for
        # eligibility is still current at the exact admission commit boundary.
        record_state = snapshot.states.get("execution_record")
        record_guard = PreparedTransition(
            state_cell=self.__record._state_cell,
            expected_state=record_state,
            new_state=record_state,
            emitter=self.__record._emitter,
            events=(),
        )
        committed = self.__control.event_stream.commit(record_guard, prepared.transition)
        if not committed.committed:
            return WorkAdmissionResult(False, committed.rejection_reason)
        event_index = (local_sequence or 1) - 1
        event_sequence = committed.events[event_index].sequence
        control_result = ControlResult(
            accepted=True, idempotent=False, reason=outcome.reason,
            state=prepared.transition.new_state.state, event_sequence=event_sequence,
        )
        return self.__control._admission_result(
            control_result, admission_id=admission_id, work_id=work_id,
            work_kind="verification", plan_operation_id=plan_operation_id,
        )

    def start_verification(self, permit: WorkPermit) -> WorkAdmissionResult:
        if not isinstance(permit, WorkPermit) or not permit.follow_up or permit.work_kind != "verification":
            raise ValueError("permit must identify follow-up verification work.")
        return self.__control.start_work(permit)

    def complete_verification(self, permit: WorkPermit) -> WorkAdmissionResult:
        if not isinstance(permit, WorkPermit) or not permit.follow_up or permit.work_kind != "verification":
            raise ValueError("permit must identify follow-up verification work.")
        return self.__control.complete_admission(permit)


def create_follow_up_admission_gate(
    control: ExecutionControl, record: ExecutionRecord,
) -> FollowUpAdmissionGate:
    """Create the sole restricted capability for post-interruption verification."""
    return FollowUpAdmissionGate(control, record, _token=_TOKEN)
