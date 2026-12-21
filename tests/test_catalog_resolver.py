import unittest

from coordinator.catalog_resolver import (
    POWERPOINT_FROM_TEXT_GOAL,
    CatalogResolver,
)
from coordinator.interaction.plan_approval import PlanApprovalManager
from coordinator.plan import Plan, PlanOperation
from coordinator.request_interpreter import RequestInterpretation


class CatalogResolverTests(unittest.TestCase):
    def setUp(self):
        self.resolver = CatalogResolver()

    def test_reports_unrecognized_request(self):
        result = self.resolver.resolve(RequestInterpretation(operation_id=None))
        self.assertFalse(result.resolved)
        self.assertEqual(result.error_code, "unrecognized_request")

    def test_reports_missing_goal_parameters(self):
        result = self.resolver.resolve(
            RequestInterpretation(operation_id=POWERPOINT_FROM_TEXT_GOAL)
        )
        self.assertFalse(result.resolved)
        self.assertEqual(result.missing_parameters, ("input_path", "output_path"))

    def test_rejects_unknown_operation_or_goal(self):
        result = self.resolver.resolve(
            RequestInterpretation(operation_id="invented_operation")
        )
        self.assertEqual(result.error_code, "unknown_catalog_operation")

    def test_rejects_unknown_goal_parameters(self):
        result = self.resolver.resolve(
            RequestInterpretation(
                operation_id=POWERPOINT_FROM_TEXT_GOAL,
                parameters={
                    "input_path": "source.txt",
                    "output_path": "result.pptx",
                    "unexpected": "value",
                },
            )
        )
        self.assertEqual(result.error_code, "unknown_parameter")

    def test_builds_validated_two_operation_plan(self):
        result = self.resolver.resolve(
            RequestInterpretation(
                operation_id=POWERPOINT_FROM_TEXT_GOAL,
                parameters={
                    "input_path": "source.txt",
                    "output_path": "result.pptx",
                },
            )
        )
        self.assertTrue(result.resolved, result.validation.errors if result.validation else None)
        self.assertEqual(len(result.plan.operations), 2)

        extraction, creation = result.plan.operations
        self.assertEqual(extraction.id, "read-source")
        self.assertEqual(extraction.operation, "extract_slide_content")
        self.assertEqual(extraction.parameters["input_path"], "source.txt")
        self.assertEqual(creation.id, "create-slide")
        self.assertEqual(creation.operation, "create_slide_from_text")
        self.assertEqual(creation.parameters["content"], {"$ref": "read-source.content"})
        self.assertEqual(creation.parameters["output_path"], "result.pptx")

    def test_rejects_invalid_parameter_types(self):
        result = self.resolver.resolve(
            RequestInterpretation(
                operation_id=POWERPOINT_FROM_TEXT_GOAL,
                parameters={"input_path": 123, "output_path": "result.pptx"},
            )
        )
        self.assertFalse(result.resolved)
        self.assertEqual(result.error_code, "plan_validation_failed")

    def test_describes_plan_from_catalog(self):
        result = self.resolver.resolve(
            RequestInterpretation(
                operation_id=POWERPOINT_FROM_TEXT_GOAL,
                parameters={"input_path": "source.txt", "output_path": "result.pptx"},
            )
        )
        definitions = self.resolver.describe_plan(result.plan)
        self.assertEqual(
            [item.operation_id for item in definitions],
            ["extract_slide_content", "create_slide_from_text"],
        )
        self.assertIn("PowerPoint slide", definitions[1].description)

    def test_describes_multiple_operations_in_plan_order(self):
        plan = Plan(
            plan_id="test-plan",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="extract_slide_content",
                    parameters={"input_path": "one.txt"},
                ),
                PlanOperation(
                    id="operation-2",
                    operation="create_slide_from_text",
                    parameters={
                        "content": {"title": "Title", "summary": "Summary", "key_points": []},
                        "output_path": "two.pptx",
                    },
                ),
            ],
        )
        definitions = self.resolver.describe_plan(plan)
        self.assertEqual(
            [item.operation_id for item in definitions],
            ["extract_slide_content", "create_slide_from_text"],
        )

    def test_describe_plan_does_not_mutate_plan(self):
        plan = Plan(
            plan_id="test-plan",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="create_slide_from_text",
                    parameters={
                        "content": {"title": "Title", "summary": "Summary", "key_points": []},
                        "output_path": "result.pptx",
                    },
                )
            ],
        )
        original_parameters = dict(plan.operations[0].parameters)
        self.resolver.describe_plan(plan)
        self.assertEqual(plan.operations[0].parameters, original_parameters)

    def test_describe_plan_does_not_change_approval_digest(self):
        plan = Plan(
            plan_id="test-plan",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="create_slide_from_text",
                    parameters={
                        "content": {"title": "Title", "summary": "Summary", "key_points": []},
                        "output_path": "result.pptx",
                    },
                )
            ],
        )
        approvals = PlanApprovalManager()
        approvals.approve("request-1", plan)
        self.resolver.describe_plan(plan)
        self.assertTrue(approvals.verify("request-1", plan))


if __name__ == "__main__":
    unittest.main()
