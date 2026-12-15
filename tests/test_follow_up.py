"""Typed follow-up deadline resolution contracts."""

import unittest
from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone

from coordinator.follow_up import FollowUpResolution
from coordinator.execution_record import OperationResult, VerificationResult
from tests.test_execution_record import started_record

BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


class FollowUpResolutionModelTests(unittest.TestCase):
    def test_readiness_resolution_requires_unknown_and_started_admission_identity(self):
        item = FollowUpResolution(
            category="readiness", plan_operation_id="first",
            work_kind="condition_evaluation", status="unknown",
            finalized_at=BASE_TIME, admission_id="condition-1", work_id="condition-work",
        )
        self.assertEqual(item.status, "unknown")
        with self.assertRaises(FrozenInstanceError):
            item.status = "verified"
        with self.assertRaises(ValueError):
            FollowUpResolution(
                category="readiness", plan_operation_id="first",
                work_kind="condition_evaluation", status="indeterminate",
                finalized_at=BASE_TIME, admission_id="condition-1", work_id="condition-work",
            )
        with self.assertRaises(ValueError):
            FollowUpResolution(
                category="readiness", plan_operation_id="first",
                work_kind="condition_evaluation", status="unknown", finalized_at=BASE_TIME,
            )

    def test_execution_and_verification_statuses_are_category_specific(self):
        execution = FollowUpResolution(
            category="execution", plan_operation_id="first", work_kind="invocation",
            status="indeterminate", finalized_at=BASE_TIME,
            admission_id="invoke-1", work_id="invoke-work",
        )
        verification = FollowUpResolution(
            category="verification", plan_operation_id="first", work_kind="verification",
            status="not_verifiable", finalized_at=BASE_TIME,
        )
        self.assertEqual(execution.category, "execution")
        self.assertEqual(verification.status, "not_verifiable")
        with self.assertRaises(ValueError):
            FollowUpResolution(
                category="verification", plan_operation_id="first", work_kind="verification",
                status="unknown", finalized_at=BASE_TIME,
            )


class ExecutionRecordFollowUpResolutionTests(unittest.TestCase):
    def setUp(self):
        self.record, _ = started_record()
        self.started_at = BASE_TIME + timedelta(seconds=3)
        self.deadline = self.started_at + timedelta(seconds=10)
        self.record.set_follow_up_window(started_at=self.started_at, deadline=self.deadline)

    def test_rejects_resolution_before_deadline(self):
        item = FollowUpResolution(
            category="readiness", plan_operation_id="first", work_kind="condition_evaluation",
            status="unknown", finalized_at=self.deadline - timedelta(seconds=1),
            admission_id="condition-1", work_id="condition-work",
        )
        with self.assertRaisesRegex(ValueError, "invalid_follow_up_window"):
            self.record.record_follow_up_resolution(item)

    def test_records_readiness_unknown_without_fabricating_stage_result(self):
        item = FollowUpResolution(
            category="readiness", plan_operation_id="first", work_kind="condition_evaluation",
            status="unknown", finalized_at=self.deadline,
            admission_id="condition-1", work_id="condition-work",
        )
        self.record.record_follow_up_resolution(item)
        self.assertEqual(self.record.follow_up_resolutions, (item,))
        self.assertEqual(self.record.precondition_results, ())
        self.assertEqual(self.record.events[-1].event_type, "follow_up_item_finalized")
        self.assertEqual(self.record.status, "running")

    def test_execution_finalization_updates_operation_to_indeterminate(self):
        self.record.update_operation_result(OperationResult("first", "running"))
        item = FollowUpResolution(
            category="execution", plan_operation_id="first", work_kind="invocation",
            status="indeterminate", finalized_at=self.deadline,
            admission_id="invoke-1", work_id="invoke-work",
        )
        self.record.record_follow_up_resolution(item)
        self.assertEqual(self.record.operation_results[0].execution_status, "indeterminate")
        self.assertEqual(self.record.follow_up_resolutions, (item,))

    def test_verification_finalization_records_not_verifiable_result(self):
        self.record.update_operation_result(OperationResult("first", "running"))
        item = FollowUpResolution(
            category="verification", plan_operation_id="first", work_kind="verification",
            status="not_verifiable", finalized_at=self.deadline,
        )
        self.record.record_follow_up_resolution(item)
        self.assertEqual(self.record.verification_results, (
            VerificationResult("first", "not_verifiable", errors=("follow_up_deadline_expired",)),
        ))

    def test_rejects_duplicate_resolution(self):
        item = FollowUpResolution(
            category="readiness", plan_operation_id="first", work_kind="availability_probe",
            status="unknown", finalized_at=self.deadline,
            admission_id="probe-1", work_id="probe-work",
        )
        self.record.record_follow_up_resolution(item)
        with self.assertRaisesRegex(RuntimeError, "follow_up_resolution_already_recorded"):
            self.record.record_follow_up_resolution(item)

    def test_resolution_requires_matching_operation_state(self):
        item = FollowUpResolution(
            category="execution", plan_operation_id="first", work_kind="invocation",
            status="indeterminate", finalized_at=self.deadline,
            admission_id="invoke-1", work_id="invoke-work",
        )
        with self.assertRaisesRegex(RuntimeError, "invalid_lifecycle_state"):
            self.record.record_follow_up_resolution(item)

