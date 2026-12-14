"""Tests for atomic Executor commits across record and control state."""

import unittest
from datetime import datetime, timezone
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


def _control_contract(event_type):
    def validate(data):
        if set(data) != {"_control", "payload"}:
            return False
        metadata, payload = data["_control"], data["payload"]
        if set(metadata) != _CONTROL_METADATA or not isinstance(payload, Mapping):
            return False
        if event_type == "cancellation_requested":
            return (
                isinstance(metadata["request_id"], str)
                and metadata["request_id"]
                and all(metadata[key] is None for key in ("cause", "timeout_scope", "deadline"))
                and not payload
            )
        return False

    return EventContract(event_type, 1, frozenset({"execution_control"}), validate)


def _context(run_id="run-executor"):
    contracts = [
        *(_record_contract(name) for name in _RECORD_PAYLOADS),
        _control_contract("cancellation_requested"),
    ]
    stream = EventStream(run_id=run_id, contracts=contracts)
    record_emitter = stream.register_emitter("execution_record")
    control_emitter = stream.register_emitter("execution_control")
    plan = Plan(
        plan_id="plan-executor",
        operations=[
            PlanOperation(
                id="first",
                operation="create_slide_from_text",
                parameters={"input_path": "first.txt", "output_path": "first.pptx"},
            ),
            PlanOperation(
                id="second",
                operation="create_slide_from_text",
                parameters={"input_path": "second.txt", "output_path": "second.pptx"},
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


if __name__ == "__main__":
    unittest.main()
