"""Tests for read-only precondition evaluation and aggregation."""

import unittest
from dataclasses import FrozenInstanceError

from coordinator.catalog import ConditionDefinition
from coordinator.conditions import (
    ConditionCheckResult,
    ConditionContextView,
    ConditionEvaluationRequest,
    ConditionEvaluator,
    aggregate_precondition_result,
)
from coordinator.execution_control import ExecutionControlView


class Control:
    def __init__(self):
        self.state = "active"
        self.scope = "plan_execution"

    def view(self):
        return ExecutionControlView(
            run_id="run-1",
            state=self.state,
            interruption_cause=None,
            interruption_sequence=None,
            pending_request_id=None,
            scope=self.scope,
            remaining_time_seconds=10.0,
        )


class Checker:
    def __init__(self, result=None):
        self.result = result or ConditionCheckResult("satisfied", {"observed": True})
        self.calls = 0

    def evaluate(self, request, timeout_seconds):
        self.calls += 1
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def make_request(condition=None, control=None):
    return ConditionEvaluationRequest(
        plan_operation_id="operation-1",
        operation_id="create_slide_from_text",
        condition=condition or ConditionDefinition(
            "source_file_readable", "The source file exists and is readable."
        ),
        resolved_parameters={"input_path": "C:/input.txt"},
        context=ConditionContextView(
            environment={"platform": "windows"},
            resources={"source": {"exists": True}},
            application={"name": "PowerPoint"},
        ),
        control_view_provider=control or Control(),
    )


class ConditionEvaluatorTests(unittest.TestCase):
    def test_evaluates_one_declared_condition(self):
        checker = Checker()
        result = ConditionEvaluator({"source_file_readable": checker}).evaluate(
            make_request(), 2.0
        )

        self.assertEqual(result.status, "satisfied")
        self.assertEqual(result.condition_id, "source_file_readable")
        self.assertEqual(result.evidence["observed"], True)
        self.assertEqual(checker.calls, 1)

    def test_unknown_when_no_checker_is_configured(self):
        result = ConditionEvaluator({}).evaluate(make_request(), 2.0)

        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.reason_code, "condition_checker_not_configured")

    def test_checker_error_is_unknown_without_exception_text(self):
        checker = Checker(RuntimeError("private-path-and-token"))
        result = ConditionEvaluator({"source_file_readable": checker}).evaluate(
            make_request(), 2.0
        )

        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.reason_code, "condition_evaluation_error")
        self.assertNotIn("private-path-and-token", repr(result))

    def test_checker_timeout_is_unknown(self):
        checker = Checker(TimeoutError("private detail"))
        result = ConditionEvaluator({"source_file_readable": checker}).evaluate(
            make_request(), 2.0
        )

        self.assertEqual(result.status, "unknown")
        self.assertEqual(result.reason_code, "condition_evaluation_timeout")

    def test_interruption_before_evaluation_prevents_observation(self):
        control = Control()
        control.state = "interrupted"
        control.scope = "post_interruption_follow_up"
        checker = Checker()
        result = ConditionEvaluator({"source_file_readable": checker}).evaluate(
            make_request(control=control), 2.0
        )

        self.assertEqual(result.status, "unknown")
        self.assertEqual(
            result.reason_code, "interrupted_before_condition_evaluation"
        )
        self.assertEqual(checker.calls, 0)

    def test_not_satisfied_is_preserved_as_conclusive_evidence(self):
        checker = Checker(ConditionCheckResult(
            "not_satisfied", {"exists": False}, "source_missing"
        ))
        result = ConditionEvaluator({"source_file_readable": checker}).evaluate(
            make_request(), 2.0
        )

        self.assertEqual(result.status, "not_satisfied")
        self.assertEqual(result.reason_code, "source_missing")

    def test_request_and_result_are_immutable(self):
        request = make_request()
        result = ConditionEvaluator({
            "source_file_readable": Checker()
        }).evaluate(request, 2.0)

        with self.assertRaises(TypeError):
            request.resolved_parameters["new"] = "value"
        with self.assertRaises(FrozenInstanceError):
            result.status = "unknown"
        with self.assertRaises(TypeError):
            result.evidence["new"] = "value"

    def test_rejects_non_positive_timeout(self):
        evaluator = ConditionEvaluator({"source_file_readable": Checker()})
        for value in (0, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                evaluator.evaluate(make_request(), value)


class PreconditionAggregationTests(unittest.TestCase):
    def setUp(self):
        self.conditions = (
            ConditionDefinition("first", "First condition."),
            ConditionDefinition("second", "Second condition."),
            ConditionDefinition("third", "Third condition."),
        )

    def evaluation(self, condition_id, status):
        from coordinator.conditions import ConditionEvaluation

        return ConditionEvaluation(
            plan_operation_id="operation-1",
            operation_id="create_slide_from_text",
            condition_id=condition_id,
            status=status,
            evidence={},
        )

    def test_aggregates_all_satisfied(self):
        result = aggregate_precondition_result(
            plan_operation_id="operation-1",
            operation_id="create_slide_from_text",
            conditions=self.conditions,
            evaluations=tuple(
                self.evaluation(condition.condition_id, "satisfied")
                for condition in self.conditions
            ),
        )

        self.assertEqual(result.status, "satisfied")
        self.assertEqual(
            [item.condition_id for item in result.evaluations],
            ["first", "second", "third"],
        )

    def test_not_satisfied_takes_precedence_over_unknown(self):
        result = aggregate_precondition_result(
            plan_operation_id="operation-1",
            operation_id="create_slide_from_text",
            conditions=self.conditions,
            evaluations=(
                self.evaluation("first", "unknown"),
                self.evaluation("second", "not_satisfied"),
            ),
        )

        self.assertEqual(result.status, "not_satisfied")
        self.assertEqual(
            [item.status for item in result.evaluations],
            ["unknown", "not_satisfied", "unknown"],
        )
        self.assertEqual(
            result.evaluations[2].reason_code,
            "interrupted_before_condition_evaluation",
        )

    def test_unknown_blocks_otherwise_satisfied_preconditions(self):
        result = aggregate_precondition_result(
            plan_operation_id="operation-1",
            operation_id="create_slide_from_text",
            conditions=self.conditions[:2],
            evaluations=(self.evaluation("first", "satisfied"),),
        )

        self.assertEqual(result.status, "unknown")

    def test_empty_preconditions_are_satisfied_without_evaluations(self):
        result = aggregate_precondition_result(
            plan_operation_id="operation-1",
            operation_id="create_slide_from_text",
            conditions=(),
            evaluations=(),
        )

        self.assertEqual(result.status, "satisfied")
        self.assertEqual(result.evaluations, ())

    def test_preserves_catalog_order_not_completion_order(self):
        result = aggregate_precondition_result(
            plan_operation_id="operation-1",
            operation_id="create_slide_from_text",
            conditions=self.conditions[:2],
            evaluations=(
                self.evaluation("second", "satisfied"),
                self.evaluation("first", "satisfied"),
            ),
        )

        self.assertEqual(
            [item.condition_id for item in result.evaluations],
            ["first", "second"],
        )

    def test_rejects_duplicate_and_undeclared_evaluations(self):
        duplicate = self.evaluation("first", "satisfied")
        with self.assertRaises(ValueError):
            aggregate_precondition_result(
                plan_operation_id="operation-1",
                operation_id="create_slide_from_text",
                conditions=self.conditions,
                evaluations=(duplicate, duplicate),
            )
        with self.assertRaises(ValueError):
            aggregate_precondition_result(
                plan_operation_id="operation-1",
                operation_id="create_slide_from_text",
                conditions=self.conditions,
                evaluations=(self.evaluation("outside", "satisfied"),),
            )


if __name__ == "__main__":
    unittest.main()
