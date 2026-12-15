"""Tests for pure post-interruption pending-work detection."""

import unittest
from dataclasses import dataclass
from datetime import datetime, timezone

from coordinator.execution_control import (
    ControlEvent,
    ExecutionControlSnapshot,
    ExecutionControlState,
    WorkAdmission,
)
from coordinator.execution_record import (
    ExecutionRecordView,
    OperationResult,
    VerificationResult,
)
from coordinator.pending_work import detect_pending_work

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class StageResult:
    plan_operation_id: str


def admission(admission_id, work_id, work_kind, operation_id="op-1", status="started"):
    return WorkAdmission(
        admission_id=admission_id,
        work_id=work_id,
        work_kind=work_kind,
        stage_admission_id="stage-1",
        plan_operation_id=operation_id,
        status=status,
    )


def control_snapshot(admissions=(), started=(), run_id="run-1"):
    ledger = {item.admission_id: item for item in admissions}
    events = tuple(
        ControlEvent(
            run_id=run_id,
            sequence=index,
            timestamp=NOW,
            event_type="work_started",
            data={
                "admission_id": item.admission_id,
                "work_id": item.work_id,
                "work_kind": item.work_kind,
            },
        )
        for index, item in enumerate(started, start=1)
    )
    return ExecutionControlSnapshot(
        run_id=run_id,
        state=ExecutionControlState(state="interrupted", admissions=ledger),
        events=events,
    )


def record_view(
    *,
    run_id="run-1",
    operations=(),
    authorization=(),
    preconditions=(),
    availability=(),
    verifications=(),
):
    return ExecutionRecordView(
        run_id=run_id,
        plan_id="plan-1",
        status="running",
        created_at=NOW,
        started_at=NOW,
        finished_at=None,
        validation_result=None,
        authorization_results=tuple(authorization),
        precondition_results=tuple(preconditions),
        availability_results=tuple(availability),
        operation_results=tuple(operations),
        verification_results=tuple(verifications),
        events=(),
        follow_up_started_at=None,
        follow_up_deadline=None,
    )


class PendingWorkDetectionTests(unittest.TestCase):
    def test_started_readiness_work_is_reported_by_kind_and_admission(self):
        authorization = admission("auth-adm", "auth-work", "authorization_evaluation")
        condition = admission("condition-adm", "condition-42", "condition_evaluation")
        control = control_snapshot(
            (authorization, condition), (authorization, condition)
        )

        pending = detect_pending_work(control, record_view())

        self.assertEqual(
            [(item.work_kind, item.admission_id, item.work_id) for item in pending.readiness],
            [
                ("authorization_evaluation", "auth-adm", "auth-work"),
                ("condition_evaluation", "condition-adm", "condition-42"),
            ],
        )
        self.assertEqual(pending.run_id, "run-1")
        self.assertFalse(pending.is_empty)

    def test_admitted_but_unstarted_readiness_is_not_pending(self):
        admitted = admission(
            "availability-adm", "availability-work", "availability_probe",
            status="admitted",
        )
        pending = detect_pending_work(control_snapshot((admitted,)), record_view())
        self.assertEqual(pending.readiness, ())

    def test_operation_level_stage_result_resolves_started_readiness(self):
        started = admission("auth-adm", "auth-work", "authorization_evaluation")
        pending = detect_pending_work(
            control_snapshot((started,), (started,)),
            record_view(authorization=(StageResult("op-1"),)),
        )
        self.assertEqual(pending.readiness, ())

    def test_started_invocation_requires_record_dispatch_and_leaves_verification_pending(self):
        invocation = admission("invoke-adm", "invoke-work", "invocation")
        operation = OperationResult("op-1", execution_status="running")

        pending = detect_pending_work(
            control_snapshot((invocation,), (invocation,)),
            record_view(operations=(operation,)),
        )

        self.assertEqual(len(pending.execution), 1)
        self.assertEqual(pending.execution[0].admission_id, "invoke-adm")
        self.assertEqual(len(pending.verification), 1)
        self.assertEqual(pending.verification[0].plan_operation_id, "op-1")

    def test_invocation_start_without_record_dispatch_is_not_execution_pending(self):
        invocation = admission("invoke-adm", "invoke-work", "invocation")
        operation = OperationResult("op-1", execution_status="not_started")

        pending = detect_pending_work(
            control_snapshot((invocation,), (invocation,)),
            record_view(operations=(operation,)),
        )

        self.assertEqual(pending.execution, ())
        self.assertEqual(pending.verification, ())

    def test_running_operation_without_started_invocation_is_inconsistent(self):
        operation = OperationResult("op-1", execution_status="running")
        with self.assertRaisesRegex(ValueError, "exactly one correlatable"):
            detect_pending_work(
                control_snapshot(),
                record_view(operations=(operation,)),
            )

    def test_ambiguous_started_invocations_are_rejected(self):
        first = admission("invoke-a", "invoke-work-a", "invocation")
        second = admission("invoke-b", "invoke-work-b", "invocation")
        operation = OperationResult("op-1", execution_status="running")
        with self.assertRaisesRegex(ValueError, "exactly one correlatable"):
            detect_pending_work(
                control_snapshot((first, second), (first, second)),
                record_view(operations=(operation,)),
            )

    def test_closed_control_scope_returns_no_pending_work(self):
        closed = ExecutionControlSnapshot(
            run_id="run-1",
            state=ExecutionControlState(
                state="interrupted",
                scope_closed=True,
            ),
            events=(),
        )
        pending = detect_pending_work(
            closed,
            record_view(operations=(OperationResult("op-1", execution_status="succeeded"),)),
        )
        self.assertTrue(pending.is_empty)

    def test_terminal_dispatch_remains_verification_pending_without_verdict(self):
        operation = OperationResult("op-1", execution_status="indeterminate")
        pending = detect_pending_work(
            control_snapshot(),
            record_view(operations=(operation,)),
        )
        self.assertEqual(len(pending.verification), 1)
        self.assertIsNone(pending.verification[0].admission_id)

    def test_superseded_verification_admission_does_not_block_new_obligation(self):
        superseded = admission(
            "verify-old", "verify-old-work", "verification", status="completed",
        )
        operation = OperationResult("op-1", execution_status="succeeded")
        pending = detect_pending_work(
            control_snapshot((superseded,)),
            record_view(operations=(operation,)),
        )
        self.assertEqual(len(pending.verification), 1)
        self.assertIsNone(pending.verification[0].admission_id)

    def test_verification_result_resolves_verification_obligation(self):
        operation = OperationResult("op-1", execution_status="succeeded")
        verdict = VerificationResult("op-1", status="not_verifiable")
        pending = detect_pending_work(
            control_snapshot(),
            record_view(operations=(operation,), verifications=(verdict,)),
        )
        self.assertEqual(pending.verification, ())
        self.assertTrue(pending.is_empty)

    def test_verification_admission_is_attached_to_operation_obligation(self):
        verification = admission(
            "verify-adm", "verify-work", "verification", status="admitted"
        )
        operation = OperationResult("op-1", execution_status="failed")
        pending = detect_pending_work(
            control_snapshot((verification,)),
            record_view(operations=(operation,)),
        )
        self.assertEqual(pending.verification[0].admission_id, "verify-adm")
        self.assertEqual(pending.verification[0].admission_status, "admitted")

    def test_detection_requires_acknowledged_interruption(self):
        active = ExecutionControlSnapshot(
            run_id="run-1",
            state=ExecutionControlState(),
            events=(),
        )
        with self.assertRaisesRegex(ValueError, "interruption acknowledgement"):
            detect_pending_work(active, record_view())

    def test_snapshots_from_different_runs_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "different runs"):
            detect_pending_work(control_snapshot(run_id="run-a"), record_view(run_id="run-b"))

    def test_started_event_must_match_canonical_admission(self):
        started = admission("auth-adm", "auth-work", "authorization_evaluation")
        malformed = ControlEvent(
            run_id="run-1",
            sequence=1,
            timestamp=NOW,
            event_type="work_started",
            data={
                "admission_id": "auth-adm",
                "work_id": "forged-work",
                "work_kind": "authorization_evaluation",
            },
        )
        control = ExecutionControlSnapshot(
            run_id="run-1",
            state=ExecutionControlState(state="interrupted", admissions={"auth-adm": started}),
            events=(malformed,),
        )
        with self.assertRaisesRegex(ValueError, "does not match"):
            detect_pending_work(control, record_view())


if __name__ == "__main__":
    unittest.main()
