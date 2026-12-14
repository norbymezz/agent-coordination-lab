"""Tests for authoritative execution records and immutable views."""

import unittest
from dataclasses import FrozenInstanceError, dataclass
from datetime import datetime, timedelta, timezone

from coordinator.execution_record import (
    ExecutionRecord,
    ExecutionRecordState,
    ValidatedPlanOperation,
    OperationResult,
    VerificationResult,
)
from coordinator.plan import Plan, PlanOperation
from coordinator.validator import validate_plan


BASE_TIME = datetime(2026, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class StageResult:
    plan_operation_id: str
    operation_id: str


@dataclass(frozen=True)
class MutableNestedStageResult:
    plan_operation_id: str
    operation_id: str
    evidence: dict[str, str]


def valid_plan() -> Plan:
    return Plan(
        plan_id="plan-1",
        operations=[
            PlanOperation(
                id="first",
                operation="create_slide_from_text",
                parameters={"input_path": "source.txt", "output_path": "first.pptx"},
            ),
            PlanOperation(
                id="second",
                operation="create_slide_from_text",
                parameters={"input_path": "other.txt", "output_path": "second.pptx"},
            ),
        ],
    )


def started_record() -> tuple[ExecutionRecord, Plan]:
    plan = valid_plan()
    record = ExecutionRecord(run_id="run-1", plan_id=plan.plan_id, created_at=BASE_TIME)
    record.record_validation_result(validate_plan(plan), timestamp=BASE_TIME + timedelta(seconds=1))
    record.start(plan, timestamp=BASE_TIME + timedelta(seconds=2))
    return record, plan


class ExecutionRecordTests(unittest.TestCase):
    def test_record_starts_pending_with_creation_event(self) -> None:
        record = ExecutionRecord(run_id="run-1", plan_id="plan-1", created_at=BASE_TIME)

        self.assertEqual(record.status, "pending")
        self.assertIsNone(record.started_at)
        self.assertIsNone(record.finished_at)
        self.assertEqual(len(record.operation_results), 0)
        self.assertEqual(record.events[0].event_type, "record_created")
        self.assertEqual(record.events[0].sequence, 1)

    def test_validation_failure_closes_without_operation_results(self) -> None:
        invalid_plan = Plan(plan_id="plan-1", operations=[])
        record = ExecutionRecord(run_id="run-1", plan_id="plan-1", created_at=BASE_TIME)

        record.record_validation_result(
            validate_plan(invalid_plan), timestamp=BASE_TIME + timedelta(seconds=1)
        )

        self.assertEqual(record.status, "validation_failed")
        self.assertIsNotNone(record.finished_at)
        self.assertEqual(record.operation_results, ())
        with self.assertRaises(RuntimeError):
            record.start(invalid_plan)

    def test_successful_validation_and_start_create_ordered_slots(self) -> None:
        record, _ = started_record()

        self.assertEqual(record.status, "running")
        self.assertEqual(
            [item.plan_operation_id for item in record.operation_results],
            ["first", "second"],
        )
        self.assertEqual(
            [item.execution_status for item in record.operation_results],
            ["not_started", "not_started"],
        )
        self.assertIsNotNone(record.started_at)

    def test_start_requires_successful_validation_and_matching_plan(self) -> None:
        plan = valid_plan()
        record = ExecutionRecord(run_id="run-1", plan_id=plan.plan_id, created_at=BASE_TIME)
        with self.assertRaises(RuntimeError):
            record.start(plan)

        record.record_validation_result(validate_plan(plan))
        other_plan = Plan(plan_id="different", operations=plan.operations)
        with self.assertRaises(ValueError):
            record.start(other_plan)
        same_id_different_instance = Plan(plan_id=plan.plan_id, operations=plan.operations)
        with self.assertRaises(ValueError):
            record.start(same_id_different_instance)

        mutated_plan = valid_plan()
        mutated_record = ExecutionRecord(
            run_id="run-2", plan_id=mutated_plan.plan_id, created_at=BASE_TIME
        )
        mutated_record.record_validation_result(validate_plan(mutated_plan))
        mutated_plan.operations.append(
            PlanOperation(id="third", operation="create_slide_from_text")
        )
        with self.assertRaises(ValueError):
            mutated_record.start(mutated_plan)

    def test_unknown_operation_result_is_rejected(self) -> None:
        record, _ = started_record()
        with self.assertRaises(ValueError):
            record.update_operation_result(OperationResult(plan_operation_id="missing"))

    def test_operation_result_transitions_follow_lifecycle(self) -> None:
        record, _ = started_record()
        record.update_operation_result(
            OperationResult(plan_operation_id="first", execution_status="running")
        )
        record.update_operation_result(
            OperationResult(
                plan_operation_id="first",
                execution_status="succeeded",
                data={"slide_count": 1},
            )
        )
        with self.assertRaises(RuntimeError):
            record.update_operation_result(
                OperationResult(plan_operation_id="first", execution_status="blocked")
            )

    def test_verification_requires_dispatch_and_is_recorded_once(self) -> None:
        record, _ = started_record()
        with self.assertRaises(RuntimeError):
            record.record_verification_result(
                VerificationResult(plan_operation_id="first", status="verified")
            )

        record.update_operation_result(
            OperationResult(plan_operation_id="first", execution_status="running")
        )
        result = VerificationResult(
            plan_operation_id="first", status="verified", evidence=("artifact inspected",)
        )
        record.record_verification_result(result)
        with self.assertRaises(RuntimeError):
            record.record_verification_result(result)

    def test_success_requires_every_operation_to_be_verified(self) -> None:
        record, _ = started_record()
        with self.assertRaises(RuntimeError):
            record.close("success")

        for index, operation_id in enumerate(("first", "second"), start=3):
            record.update_operation_result(
                OperationResult(plan_operation_id=operation_id, execution_status="running"),
                timestamp=BASE_TIME + timedelta(seconds=index),
            )
            record.record_verification_result(
                VerificationResult(plan_operation_id=operation_id, status="verified"),
                timestamp=BASE_TIME + timedelta(seconds=index + 1),
            )

        record.close("success", timestamp=BASE_TIME + timedelta(seconds=10))
        self.assertEqual(record.status, "success")
        self.assertIsNotNone(record.finished_at)

    def test_pending_record_allows_only_exceptional_closure(self) -> None:
        for terminal_status in ("cancelled", "initialization_failed"):
            record = ExecutionRecord(
                run_id=f"run-{terminal_status}",
                plan_id="plan-1",
                created_at=BASE_TIME,
            )
            record.close(
                terminal_status,
                timestamp=BASE_TIME + timedelta(seconds=1),
            )
            self.assertEqual(record.status, terminal_status)
            self.assertIsNone(record.started_at)
            self.assertEqual(record.operation_results, ())
            self.assertEqual(record.events[-1].event_type, "execution_closed")
            self.assertEqual(record.events[-1].data["status"], terminal_status)

        record = ExecutionRecord(
            run_id="run-pending-invalid",
            plan_id="plan-1",
            created_at=BASE_TIME,
        )
        with self.assertRaises(RuntimeError):
            record.close("execution_failed")
        self.assertEqual(record.status, "pending")
        self.assertIsNone(record.finished_at)
        self.assertEqual(len(record.events), 1)

    def test_closed_record_rejects_mutation(self) -> None:
        invalid_plan = Plan(plan_id="plan-1", operations=[])
        record = ExecutionRecord(run_id="run-1", plan_id="plan-1", created_at=BASE_TIME)
        record.record_validation_result(validate_plan(invalid_plan))
        with self.assertRaises(RuntimeError):
            record.record_validation_result(validate_plan(invalid_plan))

    def test_read_only_view_and_nested_result_data_are_immutable(self) -> None:
        record, _ = started_record()
        source_data = {"nested": {"items": [1, 2]}}
        result = OperationResult(
            plan_operation_id="first", execution_status="running", data=source_data
        )
        source_data["nested"]["items"].append(3)
        record.update_operation_result(result)

        view = record.view()
        self.assertEqual(view.operation_results[0].data["nested"]["items"], (1, 2))
        with self.assertRaises(TypeError):
            view.operation_results[0].data["new"] = "value"
        with self.assertRaises(FrozenInstanceError):
            view.status = "success"
        with self.assertRaises(AttributeError):
            view.events.append("event")

    def test_executor_can_record_scoped_lifecycle_events(self) -> None:
        record, _ = started_record()
        record.record_event(
            "dispatch_started",
            plan_operation_id="first",
            operation_id="create_slide_from_text",
            implementation_id="powerpoint_com",
            data={"attempt": 1},
        )
        event = record.events[-1]
        self.assertEqual(event.event_type, "dispatch_started")
        self.assertEqual(event.plan_operation_id, "first")
        self.assertEqual(event.operation_id, "create_slide_from_text")
        self.assertEqual(event.implementation_id, "powerpoint_com")
        with self.assertRaises(ValueError):
            record.record_event(
                "dispatch_started",
                plan_operation_id="first",
                operation_id="different_operation",
            )

    def test_events_have_monotonic_sequence_and_immutable_data(self) -> None:
        record, _ = started_record()
        sequences = [event.sequence for event in record.events]

        self.assertEqual(sequences, list(range(1, len(sequences) + 1)))
        with self.assertRaises(TypeError):
            record.events[-1].data["changed"] = True

    def test_stage_results_are_scoped_to_known_plan_operations(self) -> None:
        record, _ = started_record()
        result = StageResult(plan_operation_id="first", operation_id="create_slide_from_text")
        record.record_stage_result("authorization", result)
        self.assertEqual(record.authorization_results, (result,))
        with self.assertRaises(ValueError):
            record.record_stage_result(
                "availability",
                StageResult(plan_operation_id="unknown", operation_id="create_slide_from_text"),
            )
        with self.assertRaises(TypeError):
            record.record_stage_result(
                "precondition",
                {"plan_operation_id": "first", "operation_id": "create_slide_from_text"},
            )
        with self.assertRaises(TypeError):
            record.record_stage_result(
                "precondition",
                MutableNestedStageResult(
                    plan_operation_id="first",
                    operation_id="create_slide_from_text",
                    evidence={"mutable": "value"},
                ),
            )

    def test_follow_up_window_requires_positive_duration_and_is_single_assignment(self) -> None:
        record, _ = started_record()
        start = BASE_TIME + timedelta(seconds=3)
        deadline = start + timedelta(seconds=30)
        record.set_follow_up_window(started_at=start, deadline=deadline)
        self.assertEqual(record.follow_up_started_at, start)
        self.assertEqual(record.follow_up_deadline, deadline)
        with self.assertRaises(RuntimeError):
            record.set_follow_up_window(started_at=start, deadline=deadline)
        with self.assertRaises(ValueError):
            record.set_follow_up_window(started_at=deadline, deadline=start)



    def test_validated_plan_operation_is_deeply_immutable(self) -> None:
        parameters = {"nested": {"items": ["a", "b"]}}
        operation = ValidatedPlanOperation(
            id="step-1",
            operation="create_slide_from_text",
            parameters=parameters,
        )
        parameters["nested"]["items"].append("changed")

        self.assertEqual(operation.parameters["nested"]["items"], ("a", "b"))
        with self.assertRaises(TypeError):
            operation.parameters["nested"]["new"] = "value"
        with self.assertRaises(FrozenInstanceError):
            operation.id = "changed"

    def test_execution_record_state_is_frozen_and_copies_collections(self) -> None:
        operation_ids = {"step-1": "create_slide_from_text"}
        state = ExecutionRecordState(
            status="pending",
            created_at=BASE_TIME,
            operation_ids=operation_ids,
        )
        operation_ids["step-2"] = "other_operation"

        self.assertEqual(dict(state.operation_ids), {"step-1": "create_slide_from_text"})
        with self.assertRaises(TypeError):
            state.operation_ids["step-2"] = "other_operation"
        with self.assertRaises(FrozenInstanceError):
            state.status = "running"
        with self.assertRaises((AttributeError, TypeError)):
            state.extra = "not allowed"

    def test_execution_record_state_normalizes_sequences_to_tuples(self) -> None:
        stage_result = StageResult("step-1", "create_slide_from_text")
        state = ExecutionRecordState(
            status="running",
            created_at=BASE_TIME,
            authorization_results=[stage_result],
        )

        self.assertEqual(state.authorization_results, (stage_result,))

if __name__ == "__main__":
    unittest.main()
