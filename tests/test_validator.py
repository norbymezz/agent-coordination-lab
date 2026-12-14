"""Tests for declarative plan validation."""

import unittest

from coordinator.plan import Plan, PlanOperation
from coordinator.validator import validate_plan


class PlanValidatorTests(unittest.TestCase):
    def make_operation(self, **parameters: object) -> PlanOperation:
        return PlanOperation(
            id="create",
            operation="create_slide_from_text",
            parameters=parameters,
        )

    def test_valid_plan_returns_the_same_plan_without_findings(self) -> None:
        plan = Plan(
            plan_id="plan-1",
            operations=[
                self.make_operation(
                    input_path="input.txt",
                    output_path="output.pptx",
                )
            ],
        )

        result = validate_plan(plan)

        self.assertTrue(result.valid)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.warnings, [])
        self.assertIs(result.plan, plan)

    def test_empty_plan_is_rejected(self) -> None:
        result = validate_plan(Plan(plan_id="empty", operations=[]))

        self.assertFalse(result.valid)
        self.assertIsNone(result.plan)
        self.assertEqual(result.errors[0].code, "empty_plan")

    def test_duplicate_instance_ids_are_rejected(self) -> None:
        operation = self.make_operation(
            input_path="input.txt",
            output_path="output.pptx",
        )
        plan = Plan(plan_id="duplicate", operations=[operation, operation])

        result = validate_plan(plan)

        self.assertIn(
            "duplicate_operation_id",
            [issue.code for issue in result.errors],
        )

    def test_unknown_catalog_operation_is_rejected(self) -> None:
        plan = Plan(
            plan_id="unknown",
            operations=[
                PlanOperation(id="unknown", operation="not_in_catalog")
            ],
        )

        result = validate_plan(plan)

        self.assertIn("unknown_operation", [issue.code for issue in result.errors])

    def test_unknown_parameter_is_rejected(self) -> None:
        result = validate_plan(
            Plan(
                plan_id="unknown-parameter",
                operations=[
                    self.make_operation(
                        input_path="input.txt",
                        output_path="output.pptx",
                        unexpected="value",
                    )
                ],
            )
        )

        self.assertIn("unknown_parameter", [issue.code for issue in result.errors])

    def test_missing_required_parameter_is_rejected(self) -> None:
        result = validate_plan(
            Plan(
                plan_id="missing",
                operations=[
                    PlanOperation(
                        id="create",
                        operation="create_slide_from_text",
                        parameters={"input_path": "input.txt"},
                    )
                ],
            )
        )

        self.assertIn(
            "missing_required_parameter",
            [issue.code for issue in result.errors],
        )

    def test_literal_parameter_types_are_checked(self) -> None:
        result = validate_plan(
            Plan(
                plan_id="wrong-types",
                operations=[
                    self.make_operation(
                        input_path=123,
                        output_path="output.pptx",
                    )
                ],
            )
        )

        issue = next(
            issue for issue in result.errors
            if issue.code == "parameter_type_mismatch"
        )
        self.assertEqual(
            issue.path,
            "operations[0].parameters.input_path",
        )

    def test_boolean_is_not_accepted_as_integer_or_number(self) -> None:
        from coordinator.validator import _matches_type

        self.assertFalse(_matches_type(True, "integer"))
        self.assertFalse(_matches_type(False, "number"))

    def test_result_references_are_rejected_in_this_increment(self) -> None:
        result = validate_plan(
            Plan(
                plan_id="reference",
                operations=[
                    self.make_operation(
                        input_path={"$ref": {"plan_operation_id": "prior"}},
                        output_path="output.pptx",
                    )
                ],
            )
        )

        self.assertIn(
            "unsupported_reference",
            [issue.code for issue in result.errors],
        )


if __name__ == "__main__":
    unittest.main()
