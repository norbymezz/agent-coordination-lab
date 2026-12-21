"""Tests for declarative plan validation and verified result references."""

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

    def test_valid_plan_returns_the_same_plan_without_findings(self):
        plan = Plan(
            plan_id="plan-1",
            operations=[
                self.make_operation(
                    content={"title": "Title", "summary": "Summary", "key_points": []},
                    output_path="output.pptx",
                )
            ],
        )
        result = validate_plan(plan)
        self.assertTrue(result.valid, result.errors)
        self.assertEqual(result.errors, [])
        self.assertEqual(result.warnings, [])
        self.assertIs(result.plan, plan)

    def test_empty_plan_is_rejected(self):
        result = validate_plan(Plan(plan_id="empty", operations=[]))
        self.assertFalse(result.valid)
        self.assertIsNone(result.plan)
        self.assertEqual(result.errors[0].code, "empty_plan")

    def test_duplicate_instance_ids_are_rejected(self):
        operation = self.make_operation(
            content={"title": "Title", "summary": "Summary", "key_points": []},
            output_path="output.pptx",
        )
        result = validate_plan(Plan(plan_id="duplicate", operations=[operation, operation]))
        self.assertIn("duplicate_operation_id", [issue.code for issue in result.errors])

    def test_unknown_catalog_operation_is_rejected(self):
        result = validate_plan(Plan(
            plan_id="unknown",
            operations=[PlanOperation(id="unknown", operation="not_in_catalog")],
        ))
        self.assertIn("unknown_operation", [issue.code for issue in result.errors])

    def test_unknown_parameter_is_rejected(self):
        result = validate_plan(Plan(
            plan_id="unknown-parameter",
            operations=[self.make_operation(
                content={"title": "Title", "summary": "Summary", "key_points": []},
                output_path="output.pptx",
                unexpected="value",
            )],
        ))
        self.assertIn("unknown_parameter", [issue.code for issue in result.errors])

    def test_missing_required_parameter_is_rejected(self):
        result = validate_plan(Plan(
            plan_id="missing",
            operations=[PlanOperation(
                id="create",
                operation="create_slide_from_text",
                parameters={"content": {"title": "Title", "summary": "Summary", "key_points": []}},
            )],
        ))
        self.assertIn("missing_required_parameter", [issue.code for issue in result.errors])

    def test_literal_parameter_types_are_checked(self):
        result = validate_plan(Plan(
            plan_id="wrong-types",
            operations=[self.make_operation(content=123, output_path="output.pptx")],
        ))
        issue = next(issue for issue in result.errors if issue.code == "parameter_type_mismatch")
        self.assertEqual(issue.path, "operations[0].parameters.content")

    def test_boolean_is_not_accepted_as_integer_or_number(self):
        from coordinator.validator import _matches_type
        self.assertFalse(_matches_type(True, "integer"))
        self.assertFalse(_matches_type(False, "number"))

    def test_valid_reference_composes_extraction_with_slide_creation(self):
        plan = Plan(
            plan_id="extract-then-create",
            operations=[
                PlanOperation(
                    id="read-source",
                    operation="extract_slide_content",
                    parameters={"input_path": "source.txt"},
                ),
                PlanOperation(
                    id="create-slide",
                    operation="create_slide_from_text",
                    parameters={
                        "content": {"$ref": "read-source.content"},
                        "output_path": "result.pptx",
                    },
                ),
            ],
        )
        result = validate_plan(plan)
        self.assertTrue(result.valid, result.errors)

    def test_rejects_reference_to_future_operation(self):
        plan = Plan(
            plan_id="future-reference",
            operations=[
                PlanOperation(
                    id="create-slide",
                    operation="create_slide_from_text",
                    parameters={
                        "content": {"$ref": "later.content"},
                        "output_path": "result.pptx",
                    },
                ),
                PlanOperation(
                    id="later",
                    operation="extract_slide_content",
                    parameters={"input_path": "source.txt"},
                ),
            ],
        )
        result = validate_plan(plan)
        self.assertIn("future_dependency", [issue.code for issue in result.errors])

    def test_rejects_reference_with_incompatible_field_type(self):
        plan = Plan(
            plan_id="type-mismatch",
            operations=[
                PlanOperation(
                    id="read-source",
                    operation="extract_slide_content",
                    parameters={"input_path": "source.txt"},
                ),
                PlanOperation(
                    id="create-slide",
                    operation="create_slide_from_text",
                    parameters={
                        "content": {"$ref": "read-source.input_path"},
                        "output_path": "result.pptx",
                    },
                ),
            ],
        )
        result = validate_plan(plan)
        self.assertIn("reference_type_mismatch", [issue.code for issue in result.errors])

    def test_rejects_reference_to_undeclared_result_field(self):
        plan = Plan(
            plan_id="undeclared-field",
            operations=[
                PlanOperation(
                    id="read-source",
                    operation="extract_slide_content",
                    parameters={"input_path": "source.txt"},
                ),
                PlanOperation(
                    id="create-slide",
                    operation="create_slide_from_text",
                    parameters={
                        "content": {"$ref": "read-source.not_declared"},
                        "output_path": "result.pptx",
                    },
                ),
            ],
        )
        result = validate_plan(plan)
        self.assertIn("undeclared_result_field", [issue.code for issue in result.errors])

    def test_rejects_malformed_or_nested_references(self):
        for value in (
            {"$ref": 123},
            {"$ref": "first.content", "extra": True},
            {"nested": {"$ref": "first.content"}},
            [{"$ref": "first.content"}],
        ):
            with self.subTest(value=value):
                plan = Plan(
                    plan_id="malformed",
                    operations=[
                        PlanOperation(
                            id="first",
                            operation="extract_slide_content",
                            parameters={"input_path": value},
                        )
                    ],
                )
                result = validate_plan(plan)
                self.assertFalse(result.valid)

    def test_resolves_references_from_execution_context_results(self):
        from coordinator.validator import resolve_operation_parameters

        content = {"title": "Title", "summary": "Summary", "key_points": ["Point"]}
        resolved = resolve_operation_parameters(
            {
                "content": {"$ref": "read-source.content"},
                "output_path": "result.pptx",
            },
            {"read-source": {"content": content}},
        )
        self.assertEqual(resolved["content"], content)
        self.assertEqual(resolved["output_path"], "result.pptx")


if __name__ == "__main__":
    unittest.main()
