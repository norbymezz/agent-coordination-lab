
import unittest

from coordinator.catalog_resolver import CatalogResolver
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


if __name__ == "__main__":
    unittest.main()
