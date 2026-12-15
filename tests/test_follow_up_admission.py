"""Tests for the narrowly scoped post-interruption verification capability."""

import unittest
from datetime import datetime, timedelta, timezone

from coordinator.follow_up_admission import create_follow_up_admission_gate
from coordinator.execution_record import OperationResult
from tests.test_executor import _context


class FollowUpAdmissionGateTests(unittest.TestCase):
    def setUp(self):
        self.executor, self.record, self.control, self.stream = _context("follow-up-gate")
        self.now = datetime.now(timezone.utc)
        self.clock_value = [self.now]
        self.control._clock = lambda: self.clock_value[0]
        stage = self.control.admit_stage(
            admission_id="stage-1", work_id="stage-work", plan_operation_id="first",
        )
        self.assertTrue(stage.accepted)
        invocation = self.control.admit_child_work(
            admission_id="invoke-1", work_id="invoke-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="first",
        )
        self.assertTrue(invocation.accepted)
        self.assertTrue(self.control.start_work(invocation.permit).accepted)
        normal_verification = self.control.admit_child_work(
            admission_id="verify-normal", work_id="verify-normal-work", work_kind="verification",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="first",
        )
        self.assertTrue(normal_verification.accepted)
        self.normal_verification_permit = normal_verification.permit
        self.record.update_operation_result(
            OperationResult(plan_operation_id="first", execution_status="running"),
        )
        self.control.request_cancel("cancel-1")
        self.control.acknowledge_cancel("cancel-1")
        self.deadline = self.now + timedelta(minutes=5)
        self.assertTrue(self.executor.begin_follow_up(
            started_at=self.now, deadline=self.deadline,
        ).committed)
        self.gate = create_follow_up_admission_gate(self.control, self.record)

    def _finish_execution(self):
        self.record.update_operation_result(
            OperationResult(plan_operation_id="first", execution_status="succeeded"),
        )

    def test_admits_only_terminal_operation_dispatched_before_interruption(self):
        blocked = self.gate.admit_verification(
            admission_id="verify-1", work_id="verify-work", plan_operation_id="first",
        )
        self.assertFalse(blocked.accepted)
        self.assertEqual(blocked.reason, "operation_outcome_not_terminal")

        self._finish_execution()
        admitted = self.gate.admit_verification(
            admission_id="verify-1", work_id="verify-work", plan_operation_id="first",
        )
        self.assertTrue(admitted.accepted)
        self.assertTrue(admitted.permit.follow_up)
        self.assertIsNone(admitted.permit.stage_admission_id)
        self.assertEqual(admitted.permit.work_kind, "verification")
        self.assertEqual(self.control.admissions["verify-normal"].status, "completed")

    def test_follow_up_gate_cannot_admit_other_work_kinds(self):
        self._finish_execution()
        with self.assertRaises(AttributeError):
            self.gate.admit_child_work
        with self.assertRaises(ValueError):
            self.gate.start_verification(object())

    def test_duplicate_follow_up_verification_is_rejected(self):
        self._finish_execution()
        first = self.gate.admit_verification(
            admission_id="verify-1", work_id="verify-work", plan_operation_id="first",
        )
        second = self.gate.admit_verification(
            admission_id="verify-2", work_id="verify-work-2", plan_operation_id="first",
        )
        self.assertTrue(first.accepted)
        self.assertFalse(second.accepted)
        self.assertEqual(second.reason, "follow_up_verification_already_admitted")

    def test_started_follow_up_verification_can_finish_after_deadline(self):
        self._finish_execution()
        admitted = self.gate.admit_verification(
            admission_id="verify-1", work_id="verify-work", plan_operation_id="first",
        )
        self.assertTrue(admitted.accepted)
        started = self.gate.start_verification(admitted.permit)
        self.assertTrue(started.accepted)
        self.clock_value[0] = self.deadline + timedelta(seconds=1)
        self.assertTrue(self.gate.complete_verification(admitted.permit).accepted)


    def test_rejects_start_after_follow_up_deadline(self):
        self._finish_execution()
        admitted = self.gate.admit_verification(
            admission_id="verify-1", work_id="verify-work", plan_operation_id="first",
        )
        self.assertTrue(admitted.accepted)
        self.clock_value[0] = self.deadline + timedelta(seconds=1)
        rejected = self.gate.start_verification(admitted.permit)
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "follow_up_deadline_expired")

    def test_rejects_admission_exactly_at_follow_up_deadline(self):
        self._finish_execution()
        self.clock_value[0] = self.deadline
        rejected = self.gate.admit_verification(
            admission_id="verify-at-deadline", work_id="verify-at-deadline-work",
            plan_operation_id="first",
        )
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "follow_up_deadline_expired")

    def test_rejects_start_exactly_at_follow_up_deadline(self):
        self._finish_execution()
        admitted = self.gate.admit_verification(
            admission_id="verify-at-deadline", work_id="verify-at-deadline-work",
            plan_operation_id="first",
        )
        self.assertTrue(admitted.accepted)
        self.clock_value[0] = self.deadline
        rejected = self.gate.start_verification(admitted.permit)
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "follow_up_deadline_expired")

    def test_rejects_new_admission_after_follow_up_deadline(self):
        self._finish_execution()
        self.clock_value[0] = self.deadline + timedelta(seconds=1)
        rejected = self.gate.admit_verification(
            admission_id="verify-1", work_id="verify-work", plan_operation_id="first",
        )
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "follow_up_deadline_expired")

    def test_admission_is_rejected_after_atomic_follow_up_closure(self):
        self._finish_execution()
        result = self.executor.finalize_follow_up(status="timed_out", timestamp=self.deadline)
        self.assertTrue(result.committed, result.rejection_reason)
        rejected = self.gate.admit_verification(
            admission_id="verify-after-close", work_id="verify-after-close-work",
            plan_operation_id="first",
        )
        self.assertFalse(rejected.accepted)

    def test_rejects_operation_without_pre_interruption_dispatch(self):
        self.record.update_operation_result(
            OperationResult(plan_operation_id="second", execution_status="running"),
        )
        self.record.update_operation_result(
            OperationResult(plan_operation_id="second", execution_status="succeeded"),
        )
        rejected = self.gate.admit_verification(
            admission_id="verify-1", work_id="verify-work", plan_operation_id="second",
        )
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.reason, "operation_not_dispatched_before_interruption")


if __name__ == "__main__":
    unittest.main()
