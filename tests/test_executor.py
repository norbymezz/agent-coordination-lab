"""Tests for atomic Executor commits across record and control state."""

import unittest
from datetime import datetime, timedelta, timezone
from collections.abc import Mapping

from coordinator.event_stream import EventContract, EventStream
from coordinator.execution_control import ExecutionControl
from coordinator.execution_record import ExecutionRecord, OperationResult
from coordinator.executor import Executor
from coordinator.plan import Plan, PlanOperation
from coordinator.validator import validate_plan


BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


_RECORD_PAYLOADS = {
    "record_created": set(),
    "plan_validation_completed": {"valid", "error_count"},
    "execution_started": {"operation_count"},
    "operation_result_updated": {"execution_status"},
    "follow_up_started": {"deadline"},
    "follow_up_item_finalized": {"category", "work_kind", "status", "admission_id", "work_id", "reason"},
    "execution_closed": {"status"},
    "verification_result_recorded": {"verification_status"},
}


def _record_contract(event_type):
    def validate(data):
        if set(data) != {"_record", "payload"}:
            return False
        metadata, payload = data["_record"], data["payload"]
        return (
            set(metadata) == {"plan_operation_id", "operation_id", "implementation_id"}
            and all(value is None or isinstance(value, str) for value in metadata.values())
            and isinstance(payload, Mapping)
            and set(payload) == _RECORD_PAYLOADS[event_type]
        )

    return EventContract(event_type, 1, frozenset({"execution_record"}), validate)


_CONTROL_METADATA = {"request_id", "cause", "timeout_scope", "deadline"}
_CONTROL_EVENT_TYPES = ("cancellation_requested", "interruption_acknowledged", "timeout_occurred", "plan_stage_admitted", "child_work_admitted", "work_started", "work_admission_completed", "follow_up_scope_started", "follow_up_verification_admitted", "work_admission_superseded", "work_admission_finalized", "control_closed")


def _control_contract(event_type):
    def validate(data):
        if set(data) != {"_control", "payload"}:
            return False
        metadata, payload = data["_control"], data["payload"]
        if set(metadata) != _CONTROL_METADATA or not isinstance(payload, Mapping):
            return False
        if event_type == "cancellation_requested":
            return (isinstance(metadata["request_id"], str) and metadata["request_id"]
                    and all(metadata[key] is None for key in ("cause", "timeout_scope", "deadline")) and not payload)
        expected = {
            "interruption_acknowledged": set(), "timeout_occurred": {"effective"},
            "plan_stage_admitted": {"admission_id", "work_id", "plan_operation_id"},
            "child_work_admitted": {"admission_id", "work_id", "work_kind", "stage_admission_id", "plan_operation_id"},
            "work_started": {"admission_id", "work_id", "work_kind"},
            "work_admission_completed": {"admission_id", "work_id"}, "follow_up_scope_started": {"started_at"},
            "follow_up_verification_admitted": {"admission_id", "work_id", "work_kind", "plan_operation_id"},
            "work_admission_superseded": {"admission_id", "work_id", "reason"},
            "work_admission_finalized": {"admission_id", "work_id", "reason"},
            "control_closed": set(),
        }[event_type]
        if event_type == "interruption_acknowledged":
            if not metadata["request_id"] or metadata["cause"] != "cancellation": return False
        elif event_type == "timeout_occurred":
            if metadata["request_id"] is not None or metadata["cause"] != "timeout" or metadata["timeout_scope"] != "plan" or metadata["deadline"] is None: return False
        elif event_type == "follow_up_scope_started":
            if any(metadata[key] is not None for key in ("request_id", "cause", "timeout_scope")) or metadata["deadline"] is None: return False
        elif event_type not in {"plan_stage_admitted", "child_work_admitted", "work_started", "work_admission_completed", "follow_up_verification_admitted", "work_admission_superseded", "work_admission_finalized", "control_closed"}: return False
        return set(payload) == expected and all(isinstance(value, str) for value in payload.values())

    return EventContract(event_type, 1, frozenset({"execution_control"}), validate)


def _context(run_id="run-executor"):
    contracts = [*(_record_contract(name) for name in _RECORD_PAYLOADS), *(_control_contract(name) for name in _CONTROL_EVENT_TYPES)]
    stream = EventStream(run_id=run_id, contracts=contracts)
    record_emitter = stream.register_emitter("execution_record")
    control_emitter = stream.register_emitter("execution_control")
    plan = Plan(
        plan_id="plan-executor",
        operations=[
            PlanOperation(
                id="first",
                operation="create_slide_from_text",
                parameters={"content": {"title": "First", "summary": "Summary", "key_points": []}, "output_path": "first.pptx"},
            ),
            PlanOperation(
                id="second",
                operation="create_slide_from_text",
                parameters={"content": {"title": "Second", "summary": "Summary", "key_points": []}, "output_path": "second.pptx"},
            ),
        ],
    )
    record = ExecutionRecord(
        run_id=run_id,
        plan_id=plan.plan_id,
        event_stream=stream,
        emitter=record_emitter,
        created_at=BASE_TIME,
    )
    control = ExecutionControl(
        run_id=run_id,
        event_stream=stream,
        emitter=control_emitter,
    )
    record.record_validation_result(validate_plan(plan))
    record.start(plan)
    executor = Executor(
        execution_record=record,
        execution_control=control,
        event_stream=stream,
    )
    return executor, record, control, stream


class ExecutorAtomicCommitTests(unittest.TestCase):
    def test_commits_record_and_control_transitions_in_one_stream_transaction(self):
        executor, record, control, stream = _context()

        record_preparation = record.prepare_update_operation_result(
            OperationResult(plan_operation_id="first", execution_status="running")
        )
        control_preparation = control.prepare_request_cancel("cancel-1")

        self.assertIsNotNone(record_preparation.transition)
        self.assertIsNotNone(control_preparation.transition)
        before = stream.snapshot()

        result = executor.commit_prepared(
            record_transition=record_preparation.transition,
            control_transition=control_preparation.transition,
        )

        self.assertTrue(result.committed)
        self.assertEqual(len(result.events), 2)
        after = stream.snapshot()
        self.assertIsNot(before.states["execution_record"], after.states["execution_record"])
        self.assertIsNot(before.states["execution_control"], after.states["execution_control"])
        self.assertEqual(after.states["execution_record"].operation_results[0].execution_status, "running")
        self.assertEqual(after.states["execution_control"].state, "cancellation_pending")
        self.assertEqual(
            [event.event_type for event in result.events],
            ["operation_result_updated", "cancellation_requested"],
        )
        self.assertEqual(
            [event.sequence for event in result.events],
            list(range(result.events[0].sequence, result.events[0].sequence + 2)),
        )
        self.assertIs(record.events[-1].canonical_event, result.events[0])
        self.assertIs(control.events[-1].canonical_event, result.events[1])

    def test_stale_transition_rejects_both_component_changes(self):
        executor, record, control, stream = _context()

        record_preparation = record.prepare_update_operation_result(
            OperationResult(plan_operation_id="first", execution_status="running")
        )
        control_preparation = control.prepare_request_cancel("cancel-1")

        # A competing record commit makes only the record transition stale.
        record.update_operation_result(
            OperationResult(plan_operation_id="second", execution_status="running")
        )
        before = stream.snapshot()

        result = executor.commit_prepared(
            record_transition=record_preparation.transition,
            control_transition=control_preparation.transition,
        )

        self.assertFalse(result.committed)
        self.assertEqual(result.rejection_reason, "stale_state")
        after = stream.snapshot()
        self.assertIs(before.states["execution_record"], after.states["execution_record"])
        self.assertIs(before.states["execution_control"], after.states["execution_control"])
        self.assertIs(before.events, after.events)
        self.assertEqual(control.state, "active")
        self.assertEqual(record.operation_results[0].execution_status, "not_started")
        self.assertEqual(record.operation_results[1].execution_status, "running")

    def test_begin_follow_up_commits_record_and_control_together(self):
        executor, record, control, stream = _context()
        record.update_operation_result(OperationResult(plan_operation_id="first", execution_status="running"))
        stage = control.admit_stage(admission_id="stage-1", work_id="stage-work", plan_operation_id="first")
        invocation = control.admit_child_work(admission_id="invoke-1", work_id="invoke-work", work_kind="invocation", stage_admission_id=stage.permit.admission_id, plan_operation_id="first")
        self.assertTrue(control.start_work(invocation.permit).accepted)
        self.assertTrue(control.acknowledge_timeout(scope="plan", deadline=BASE_TIME + timedelta(minutes=1)).accepted)
        started_at = record.started_at + timedelta(seconds=5)
        deadline = started_at + timedelta(seconds=30)
        before = stream.snapshot()
        result = executor.begin_follow_up(started_at=started_at, deadline=deadline)
        self.assertTrue(result.committed)
        self.assertEqual([event.event_type for event in result.events], ["follow_up_started", "follow_up_scope_started"])
        after = stream.snapshot()
        self.assertIsNot(before.states["execution_record"], after.states["execution_record"])
        self.assertIsNot(before.states["execution_control"], after.states["execution_control"])
        self.assertEqual(after.states["execution_record"].follow_up_started_at, started_at)
        self.assertEqual(after.states["execution_record"].follow_up_deadline, deadline)
        self.assertEqual(after.states["execution_control"].follow_up_started_at, started_at)
        self.assertEqual(after.states["execution_control"].follow_up_deadline, deadline)
        self.assertEqual(control.view().scope, "post_interruption_follow_up")

    def test_begin_follow_up_rejects_empty_pending_work_without_mutation(self):
        executor, record, control, stream = _context()
        control.acknowledge_timeout(scope="plan", deadline=BASE_TIME + timedelta(minutes=1))
        before = stream.snapshot()
        result = executor.begin_follow_up(started_at=BASE_TIME + timedelta(seconds=5), deadline=BASE_TIME + timedelta(seconds=35))
        self.assertFalse(result.committed)
        self.assertEqual(result.rejection_reason, "no_pending_work")
        after = stream.snapshot()
        self.assertIs(before.states["execution_record"], after.states["execution_record"])
        self.assertIs(before.states["execution_control"], after.states["execution_control"])
        self.assertEqual(before.events, after.events)
        self.assertEqual(control.view().scope, "interrupted")

    def test_executor_rejects_components_from_different_streams(self):
        executor, record, control, stream = _context()
        other_executor, other_record, other_control, other_stream = _context("run-other")

        with self.assertRaisesRegex(ValueError, "supplied EventStream"):
            Executor(
                execution_record=record,
                execution_control=other_control,
                event_stream=stream,
            )

    def test_executor_rejects_transitions_for_another_state_owner(self):
        executor, record, control, stream = _context()
        other_executor, other_record, other_control, other_stream = _context("run-other")
        record_preparation = record.prepare_update_operation_result(
            OperationResult(plan_operation_id="first", execution_status="running")
        )
        other_control_preparation = other_control.prepare_request_cancel("cancel-other")

        with self.assertRaisesRegex(ValueError, "ExecutionControl"):
            executor.commit_prepared(
                record_transition=record_preparation.transition,
                control_transition=other_control_preparation.transition,
            )


    def test_deadline_finalization_resolves_execution_and_verification_and_closes_atomically(self):
        executor, record, control, stream = _context()
        record.update_operation_result(OperationResult(plan_operation_id="first", execution_status="running"))
        stage = control.admit_stage(admission_id="stage-1", work_id="stage-work", plan_operation_id="first")
        invocation = control.admit_child_work(
            admission_id="invoke-1", work_id="invoke-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="first",
        )
        self.assertTrue(control.start_work(invocation.permit).accepted)
        self.assertTrue(control.acknowledge_timeout(scope="plan", deadline=BASE_TIME + timedelta(minutes=1)).accepted)
        started_at = record.started_at + timedelta(seconds=5)
        deadline = started_at + timedelta(seconds=30)
        self.assertTrue(executor.begin_follow_up(started_at=started_at, deadline=deadline).committed)

        before = stream.snapshot()
        result = executor.finalize_follow_up(timestamp=deadline)

        self.assertTrue(result.committed, result.rejection_reason)
        self.assertTrue(stream.is_closed)
        self.assertEqual(record.status, "timed_out")
        self.assertEqual(record.finished_at, deadline)
        self.assertEqual(record.operation_results[0].execution_status, "indeterminate")
        self.assertEqual(
            [(item.category, item.status) for item in record.follow_up_resolutions],
            [("execution", "indeterminate"), ("verification", "not_verifiable")],
        )
        self.assertEqual(record.verification_results[0].status, "not_verifiable")
        self.assertTrue(control.view().scope == "closed")
        self.assertTrue(all(item.status == "completed" for item in control.admissions.values()))
        self.assertIn("execution_closed", [event.event_type for event in result.events])
        self.assertEqual(
            [event.event_type for event in result.events[-2:]],
            ["work_admission_finalized", "control_closed"],
        )
        self.assertFalse(stream.commit().committed)
        self.assertIsNot(before.events, stream.snapshot().events)
        from coordinator.execution_record import VerificationResult
        with self.assertRaises((RuntimeError, ValueError)):
            record.record_verification_result(
                VerificationResult(plan_operation_id="second", status="verified"),
            )

    def test_deadline_finalizes_readiness_as_unknown_without_fabricating_stage_result(self):
        executor, record, control, stream = _context()
        stage = control.admit_stage(admission_id="stage-1", work_id="stage-work", plan_operation_id="first")
        readiness = control.admit_child_work(
            admission_id="condition-1", work_id="condition-work", work_kind="condition_evaluation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="first",
        )
        self.assertTrue(control.start_work(readiness.permit).accepted)
        self.assertTrue(control.acknowledge_timeout(scope="plan", deadline=BASE_TIME + timedelta(minutes=1)).accepted)
        started_at = record.started_at + timedelta(seconds=5)
        deadline = started_at + timedelta(seconds=30)
        self.assertTrue(executor.begin_follow_up(started_at=started_at, deadline=deadline).committed)

        result = executor.finalize_follow_up(timestamp=deadline)

        self.assertTrue(result.committed, result.rejection_reason)
        self.assertEqual(len(record.follow_up_resolutions), 1)
        resolution = record.follow_up_resolutions[0]
        self.assertEqual((resolution.category, resolution.work_kind, resolution.status),
                         ("readiness", "condition_evaluation", "unknown"))
        self.assertEqual(record.precondition_results, ())
        self.assertEqual(record.status, "timed_out")
        self.assertTrue(stream.is_closed)

    def test_pending_follow_up_cannot_close_before_deadline(self):
        executor, record, control, stream = _context()
        record.update_operation_result(OperationResult(plan_operation_id="first", execution_status="running"))
        stage = control.admit_stage(admission_id="stage-1", work_id="stage-work", plan_operation_id="first")
        invocation = control.admit_child_work(
            admission_id="invoke-1", work_id="invoke-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="first",
        )
        self.assertTrue(control.start_work(invocation.permit).accepted)
        self.assertTrue(control.acknowledge_timeout(scope="plan", deadline=BASE_TIME + timedelta(minutes=1)).accepted)
        started_at = record.started_at + timedelta(seconds=5)
        deadline = started_at + timedelta(seconds=30)
        self.assertTrue(executor.begin_follow_up(started_at=started_at, deadline=deadline).committed)
        before = stream.snapshot()

        result = executor.finalize_follow_up(timestamp=deadline - timedelta(seconds=1))

        self.assertFalse(result.committed)
        self.assertEqual(result.rejection_reason, "follow_up_work_pending")
        self.assertIs(before.events, stream.snapshot().events)
        self.assertFalse(stream.is_closed)
        self.assertIsNone(record.finished_at)

    def test_resolved_follow_up_can_close_early_and_finalize_remaining_admissions(self):
        executor, record, control, stream = _context()
        record.update_operation_result(OperationResult(plan_operation_id="first", execution_status="running"))
        stage = control.admit_stage(admission_id="stage-1", work_id="stage-work", plan_operation_id="first")
        invocation = control.admit_child_work(
            admission_id="invoke-1", work_id="invoke-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="first",
        )
        self.assertTrue(control.start_work(invocation.permit).accepted)
        self.assertTrue(control.acknowledge_timeout(scope="plan", deadline=BASE_TIME + timedelta(minutes=1)).accepted)
        started_at = record.started_at + timedelta(seconds=5)
        deadline = started_at + timedelta(seconds=30)
        self.assertTrue(executor.begin_follow_up(started_at=started_at, deadline=deadline).committed)

        record.update_operation_result(OperationResult(plan_operation_id="first", execution_status="succeeded"))
        from coordinator.execution_record import VerificationResult
        record.record_verification_result(VerificationResult(plan_operation_id="first", status="verified"))
        self.assertTrue(control.complete_admission(invocation.permit).accepted)
        self.assertTrue(control.complete_admission(stage.permit).accepted)
        result = executor.finalize_follow_up(timestamp=started_at + timedelta(seconds=1))

        self.assertTrue(result.committed, result.rejection_reason)
        self.assertTrue(stream.is_closed)
        self.assertEqual(record.follow_up_resolutions, ())
        self.assertEqual(record.status, "timed_out")
        self.assertTrue(all(item.status == "completed" for item in control.admissions.values()))

    def test_completion_racing_with_finalization_forces_retry_from_a_new_snapshot(self):
        from unittest.mock import patch

        executor, record, control, stream = _context()
        record.update_operation_result(OperationResult(plan_operation_id="first", execution_status="running"))
        stage = control.admit_stage(admission_id="stage-1", work_id="stage-work", plan_operation_id="first")
        invocation = control.admit_child_work(
            admission_id="invoke-1", work_id="invoke-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="first",
        )
        self.assertTrue(control.start_work(invocation.permit).accepted)
        self.assertTrue(control.acknowledge_timeout(scope="plan", deadline=BASE_TIME + timedelta(minutes=1)).accepted)
        started_at = record.started_at + timedelta(seconds=5)
        deadline = started_at + timedelta(seconds=30)
        self.assertTrue(executor.begin_follow_up(started_at=started_at, deadline=deadline).committed)
        original_prepare = control.prepare_finalize_follow_up

        def complete_during_preparation(*args, **kwargs):
            record_preparation = record.prepare_update_operation_result(
                OperationResult(plan_operation_id="first", execution_status="succeeded"),
            )
            control_preparation = control.prepare_admission_completion(invocation.permit)
            self.assertIsNotNone(record_preparation.transition)
            self.assertIsNotNone(control_preparation.transition)
            completion = executor.commit_prepared(
                record_transition=record_preparation.transition,
                control_transition=control_preparation.transition,
            )
            self.assertTrue(completion.committed)
            return original_prepare(*args, **kwargs)

        before = stream.snapshot()
        with patch.object(control, "prepare_finalize_follow_up", side_effect=complete_during_preparation):
            result = executor.finalize_follow_up(timestamp=deadline)

        self.assertFalse(result.committed)
        self.assertEqual(result.rejection_reason, "stale_state")
        self.assertFalse(stream.is_closed)
        self.assertNotEqual(before.states["execution_record"], stream.snapshot().states["execution_record"])
        self.assertEqual(record.operation_results[0].execution_status, "succeeded")
        self.assertNotEqual(before.states["execution_control"], stream.snapshot().states["execution_control"])
        retry = executor.finalize_follow_up(timestamp=deadline)
        self.assertTrue(retry.committed, retry.rejection_reason)
        self.assertTrue(stream.is_closed)

    def test_duplicate_or_late_finalization_is_rejected_after_atomic_close(self):
        executor, record, control, stream = _context()
        record.update_operation_result(OperationResult(plan_operation_id="first", execution_status="running"))
        stage = control.admit_stage(admission_id="stage-1", work_id="stage-work", plan_operation_id="first")
        invocation = control.admit_child_work(
            admission_id="invoke-1", work_id="invoke-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="first",
        )
        self.assertTrue(control.start_work(invocation.permit).accepted)
        self.assertTrue(control.acknowledge_timeout(scope="plan", deadline=BASE_TIME + timedelta(minutes=1)).accepted)
        started_at = record.started_at + timedelta(seconds=5)
        deadline = started_at + timedelta(seconds=30)
        self.assertTrue(executor.begin_follow_up(started_at=started_at, deadline=deadline).committed)
        first = executor.finalize_follow_up(timestamp=deadline)
        self.assertTrue(first.committed)

        second = executor.finalize_follow_up(timestamp=deadline)

        self.assertFalse(second.committed)
        self.assertEqual(second.rejection_reason, "stream_closed")
        self.assertEqual(record.status, "timed_out")


class ExecutorInterruptedFinalizationTests(unittest.TestCase):
    def test_readiness_only_pending_work_closes_without_follow_up_window(self):
        executor, record, control, stream = _context()
        now = datetime.now(timezone.utc)
        stage = control.admit_stage(
            admission_id="stage-ready", work_id="stage-ready-work", plan_operation_id="first",
        )
        readiness = control.admit_child_work(
            admission_id="condition-ready", work_id="condition-ready-work",
            work_kind="condition_evaluation", stage_admission_id=stage.permit.admission_id,
            plan_operation_id="first",
        )
        self.assertTrue(control.start_work(readiness.permit).accepted)
        self.assertTrue(control.request_cancel("cancel-ready").accepted)
        self.assertTrue(control.acknowledge_cancel("cancel-ready").accepted)

        result = executor.finalize_interrupted(timestamp=now + timedelta(seconds=2))

        self.assertTrue(result.committed, result.rejection_reason)
        self.assertEqual(record.status, "cancelled")
        self.assertIsNone(record.follow_up_started_at)
        self.assertIsNone(record.follow_up_deadline)
        self.assertEqual(len(record.follow_up_resolutions), 1)
        resolution = record.follow_up_resolutions[0]
        self.assertEqual(
            (resolution.category, resolution.status, resolution.reason),
            ("readiness", "unknown", "interrupted_without_follow_up"),
        )
        self.assertFalse(stream.is_closed)
        self.assertEqual(control.view().scope, "closed")
        self.assertTrue(all(item.status == "completed" for item in control.admissions.values()))

    def test_no_window_finalization_rejects_terminal_eligible_verification(self):
        executor, record, control, stream = _context()
        now = datetime.now(timezone.utc)
        stage = control.admit_stage(
            admission_id="stage-eligible", work_id="stage-eligible-work", plan_operation_id="first",
        )
        invocation = control.admit_child_work(
            admission_id="invoke-eligible", work_id="invoke-eligible-work",
            work_kind="invocation", stage_admission_id=stage.permit.admission_id,
            plan_operation_id="first",
        )
        self.assertTrue(control.start_work(invocation.permit).accepted)
        record.update_operation_result(
            OperationResult("first", "running"), timestamp=now,
        )
        record.update_operation_result(
            OperationResult("first", "succeeded"), timestamp=now,
        )
        self.assertTrue(control.complete_admission(invocation.permit).accepted)
        self.assertTrue(control.complete_admission(stage.permit).accepted)
        self.assertTrue(control.request_cancel("cancel-eligible").accepted)
        self.assertTrue(control.acknowledge_cancel("cancel-eligible").accepted)
        before = stream.snapshot()

        result = executor.finalize_interrupted(timestamp=now + timedelta(seconds=2))

        self.assertFalse(result.committed)
        self.assertEqual(result.rejection_reason, "eligible_verification_pending")
        self.assertIs(before.events, stream.snapshot().events)
        self.assertIsNone(record.finished_at)
        self.assertFalse(stream.is_closed)

    def test_no_window_finalization_derives_timed_out_from_control_cause(self):
        executor, record, control, stream = _context()
        now = datetime.now(timezone.utc)
        stage = control.admit_stage(
            admission_id="stage-timeout", work_id="stage-timeout-work", plan_operation_id="first",
        )
        readiness = control.admit_child_work(
            admission_id="condition-timeout", work_id="condition-timeout-work",
            work_kind="condition_evaluation", stage_admission_id=stage.permit.admission_id,
            plan_operation_id="first",
        )
        self.assertTrue(control.start_work(readiness.permit).accepted)
        self.assertTrue(control.acknowledge_timeout(
            scope="plan", deadline=now + timedelta(seconds=1),
        ).accepted)

        result = executor.finalize_interrupted(timestamp=now + timedelta(seconds=2))

        self.assertTrue(result.committed, result.rejection_reason)
        self.assertEqual(record.status, "timed_out")
        self.assertIsNone(record.follow_up_started_at)
        self.assertFalse(stream.is_closed)

    def test_running_invocation_is_finalized_without_opening_follow_up(self):
        executor, record, control, stream = _context()
        now = datetime.now(timezone.utc)
        record.update_operation_result(
            OperationResult(plan_operation_id="first", execution_status="running"),
            timestamp=now,
        )
        stage = control.admit_stage(
            admission_id="stage-invoke", work_id="stage-invoke-work", plan_operation_id="first",
        )
        invocation = control.admit_child_work(
            admission_id="invoke-running", work_id="invoke-running-work", work_kind="invocation",
            stage_admission_id=stage.permit.admission_id, plan_operation_id="first",
        )
        self.assertTrue(control.start_work(invocation.permit).accepted)
        self.assertTrue(control.request_cancel("cancel-running").accepted)
        self.assertTrue(control.acknowledge_cancel("cancel-running").accepted)

        result = executor.finalize_interrupted(timestamp=now + timedelta(seconds=2))

        self.assertTrue(result.committed, result.rejection_reason)
        self.assertEqual(record.status, "cancelled")
        self.assertIsNone(record.follow_up_started_at)
        self.assertEqual(
            [(item.category, item.status, item.reason) for item in record.follow_up_resolutions],
            [
                ("execution", "indeterminate", "interrupted_without_follow_up"),
                ("verification", "not_verifiable", "interrupted_without_follow_up"),
            ],
        )
        self.assertEqual(record.operation_results[0].execution_status, "indeterminate")
        self.assertEqual(record.verification_results[0].status, "not_verifiable")
        self.assertFalse(stream.is_closed)


if __name__ == "__main__":
    unittest.main()
