import unittest

from coordinator.catalog_resolver import CatalogResolver
from coordinator.interaction.plan_approval import PlanApprovalManager
from coordinator.plan import Plan, PlanOperation
from coordinator.request_interpreter import RequestInterpretation


class CatalogResolverTests(unittest.TestCase):

    def setUp(self):
        self.resolver = CatalogResolver()

    def test_reports_unrecognized_request(self):
        result = self.resolver.resolve(
            RequestInterpretation(operation_id=None)
        )
        self.assertFalse(result.resolved)
        self.assertEqual(result.error_code, "unrecognized_request")

    def test_reports_missing_required_parameters(self):
        result = self.resolver.resolve(
            RequestInterpretation(
                operation_id="create_slide_from_text"
            )
        )
        self.assertFalse(result.resolved)
        self.assertEqual(
            result.missing_parameters,
            ("input_path", "output_path"),
        )

    def test_rejects_unknown_operation(self):
        result = self.resolver.resolve(
            RequestInterpretation(operation_id="invented_operation")
        )
        self.assertEqual(
            result.error_code,
            "unknown_catalog_operation",
        )

    def test_rejects_unknown_parameters(self):
        result = self.resolver.resolve(
            RequestInterpretation(
                operation_id="create_slide_from_text",
                parameters={
                    "input_path": "source.txt",
                    "output_path": "result.pptx",
                    "unexpected": "value",
                },
            )
        )
        self.assertEqual(result.error_code, "unknown_parameter")

    def test_builds_validated_plan(self):
        result = self.resolver.resolve(
            RequestInterpretation(
                operation_id="create_slide_from_text",
                parameters={
                    "input_path": "source.txt",
                    "output_path": "result.pptx",
                },
            )
        )

        self.assertTrue(result.resolved)
        self.assertIsNotNone(result.plan)
        self.assertEqual(len(result.plan.operations), 1)

        operation = result.plan.operations[0]
        self.assertEqual(operation.id, "operation-1")
        self.assertEqual(
            operation.operation,
            "create_slide_from_text",
        )
        self.assertEqual(
            operation.parameters["input_path"],
            "source.txt",
        )

    def test_rejects_invalid_parameter_types(self):
        result = self.resolver.resolve(
            RequestInterpretation(
                operation_id="create_slide_from_text",
                parameters={
                    "input_path": 123,
                    "output_path": "result.pptx",
                },
            )
        )
        self.assertFalse(result.resolved)
        self.assertEqual(
            result.error_code,
            "plan_validation_failed",
        )

    def test_describes_plan_from_catalog(self):
        result = self.resolver.resolve(
            RequestInterpretation(
                operation_id="create_slide_from_text",
                parameters={
                    "input_path": "source.txt",
                    "output_path": "result.pptx",
                },
            )
        )

        definitions = self.resolver.describe_plan(result.plan)

        self.assertEqual(len(definitions), 1)

        definition = definitions[0]
        self.assertEqual(
            definition.operation_id,
            "create_slide_from_text",
        )
        self.assertIn("PowerPoint slide", definition.description)
        self.assertEqual(
            [parameter.name for parameter in definition.parameters],
            ["input_path", "output_path"],
        )

    def test_describes_multiple_operations_in_plan_order(self):
        plan = Plan(
            plan_id="test-plan",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="create_slide_from_text",
                    parameters={},
                ),
                PlanOperation(
                    id="operation-2",
                    operation="create_slide_from_text",
                    parameters={},
                ),
            ],
        )

        definitions = self.resolver.describe_plan(plan)

        self.assertEqual(len(definitions), 2)
        self.assertEqual(
            [item.operation_id for item in definitions],
            [
                "create_slide_from_text",
                "create_slide_from_text",
            ],
        )

    def test_describe_plan_does_not_mutate_plan(self):
        plan = Plan(
            plan_id="test-plan",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="create_slide_from_text",
                    parameters={
                        "input_path": "source.txt",
                        "output_path": "result.pptx",
                    },
                )
            ],
        )

        original_parameters = dict(plan.operations[0].parameters)

        self.resolver.describe_plan(plan)

        self.assertEqual(
            plan.operations[0].parameters,
            original_parameters,
        )

    def test_describe_plan_does_not_change_approval_digest(self):

        plan = Plan(
            plan_id="test-plan",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="create_slide_from_text",
                    parameters={
                        "input_path": "source.txt",
                        "output_path": "result.pptx",
                    },
                )
            ],
        )

        approvals = PlanApprovalManager()
        approvals.approve("request-1", plan)

        self.resolver.describe_plan(plan)

        self.assertTrue(
            approvals.verify("request-1", plan)
        )

if __name__ == "__main__":
    unittest.main()
