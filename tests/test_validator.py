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

    def test_valid_reference_to_prior_declared_result_field(self) -> None:
        plan = Plan(
            plan_id="reference",
            operations=[
                PlanOperation(
                    id="create-first",
                    operation="create_slide_from_text",
                    parameters={"input_path": "source.txt", "output_path": "first.pptx"},
                ),
                PlanOperation(
                    id="create-second",
                    operation="create_slide_from_text",
                    parameters={
                        "input_path": {"$ref": "create-first.output_path"},
                        "output_path": "second.pptx",
                    },
                ),
            ],
        )
        result = validate_plan(plan)
        self.assertTrue(result.valid, result.errors)

    def test_rejects_reference_to_future_operation(self) -> None:
        plan = Plan(
            plan_id="future-reference",
            operations=[
                PlanOperation(
                    id="first",
                    operation="create_slide_from_text",
                    parameters={
                        "input_path": {"$ref": "later.output_path"},
                        "output_path": "first.pptx",
                    },
                ),
                PlanOperation(
                    id="later",
                    operation="create_slide_from_text",
                    parameters={"input_path": "source.txt", "output_path": "later.pptx"},
                ),
            ],
        )
        result = validate_plan(plan)
        self.assertIn("future_dependency", [issue.code for issue in result.errors])

    def test_rejects_reference_with_incompatible_field_type(self) -> None:
        plan = Plan(
            plan_id="type-mismatch",
            operations=[
                PlanOperation(
                    id="first",
                    operation="create_slide_from_text",
                    parameters={"input_path": "source.txt", "output_path": "first.pptx"},
                ),
                PlanOperation(
                    id="second",
                    operation="create_slide_from_text",
                    parameters={
                        "input_path": {"$ref": "first.output_size_bytes"},
                        "output_path": "second.pptx",
                    },
                ),
            ],
        )
        result = validate_plan(plan)
        self.assertIn("reference_type_mismatch", [issue.code for issue in result.errors])

    def test_rejects_reference_to_undeclared_result_field(self) -> None:
        plan = Plan(
            plan_id="undeclared-field",
            operations=[
                PlanOperation(
                    id="first",
                    operation="create_slide_from_text",
                    parameters={"input_path": "source.txt", "output_path": "first.pptx"},
                ),
                PlanOperation(
                    id="second",
                    operation="create_slide_from_text",
                    parameters={
                        "input_path": {"$ref": "first.content"},
                        "output_path": "second.pptx",
                    },
                ),
            ],
        )
        result = validate_plan(plan)
        self.assertIn("undeclared_result_field", [issue.code for issue in result.errors])

    def test_rejects_malformed_or_nested_references(self) -> None:
        for value in (
            {"$ref": 123},
            {"$ref": "first.output_path", "extra": True},
            {"nested": {"$ref": "first.output_path"}},
            [{"$ref": "first.output_path"}],
        ):
            with self.subTest(value=value):
                plan = Plan(
                    plan_id="malformed",
                    operations=[
                        PlanOperation(
                            id="first",
                            operation="create_slide_from_text",
                            parameters={"input_path": value, "output_path": "first.pptx"},
                        )
                    ],
                )
                result = validate_plan(plan)
                self.assertFalse(result.valid)

    def test_resolves_references_from_execution_context_results(self) -> None:
        from coordinator.validator import resolve_operation_parameters

        resolved = resolve_operation_parameters(
            {
                "input_path": {"$ref": "read-source.content"},
                "output_path": "result.pptx",
            },
            {"read-source": {"content": "source text"}},
        )
        self.assertEqual(resolved["input_path"], "source text")
        self.assertEqual(resolved["output_path"], "result.pptx")


if __name__ == "__main__":
    unittest.main()
