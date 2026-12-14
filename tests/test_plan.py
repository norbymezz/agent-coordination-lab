"""Tests for declarative execution plan models."""

import unittest
from dataclasses import FrozenInstanceError

from coordinator.plan import Plan, PlanOperation


class PlanModelTests(unittest.TestCase):
    def test_plan_preserves_operation_order(self) -> None:
        extract = PlanOperation(
            id="extract",
            operation="extract_text",
            parameters={"input_path": "input.txt"},
        )
        create = PlanOperation(
            id="create",
            operation="create_slide",
            parameters={"content": {"$ref": {
                "plan_operation_id": "extract",
                "result_path": "data",
            }}},
        )

        plan = Plan(plan_id="plan-1", operations=[extract, create])

        self.assertEqual(plan.operations, [extract, create])
        self.assertEqual(plan.operations[0].id, "extract")
        self.assertEqual(plan.operations[1].id, "create")

    def test_operation_parameters_default_to_empty_object(self) -> None:
        operation = PlanOperation(id="create", operation="create_slide")

        self.assertEqual(operation.parameters, {})

    def test_models_are_immutable(self) -> None:
        operation = PlanOperation(id="create", operation="create_slide")
        plan = Plan(plan_id="plan-1", operations=[operation])

        with self.assertRaises(FrozenInstanceError):
            operation.id = "changed"  # type: ignore[misc]

        with self.assertRaises(FrozenInstanceError):
            plan.plan_id = "changed"  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()
