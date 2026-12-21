"""Tests for declarative execution plan models."""

import unittest
from dataclasses import FrozenInstanceError

from coordinator.plan import Plan, PlanOperation


class PlanModelTests(unittest.TestCase):
    def test_plan_preserves_operation_order(self) -> None:
        first = PlanOperation(
            id="first",
            operation="extract_slide_content",
            parameters={"input_path": "input.txt"},
        )
        second = PlanOperation(
            id="second",
            operation="create_slide_from_text",
            parameters={
                "content": {"$ref": "first.content"},
                "output_path": "second.pptx",
            },
        )

        plan = Plan(plan_id="plan-1", operations=[first, second])

        self.assertEqual(plan.operations, [first, second])
        self.assertEqual(plan.operations[0].id, "first")
        self.assertEqual(plan.operations[1].id, "second")

    def test_operation_parameters_default_to_empty_object(self) -> None:
        operation = PlanOperation(id="create", operation="create_slide_from_text")

        self.assertEqual(operation.parameters, {})

    def test_models_are_immutable(self) -> None:
        operation = PlanOperation(id="create", operation="create_slide_from_text")
        plan = Plan(plan_id="plan-1", operations=[operation])

        with self.assertRaises(FrozenInstanceError):
            operation.id = "changed"  # type: ignore[misc]

        with self.assertRaises(FrozenInstanceError):
            plan.plan_id = "changed"  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()
