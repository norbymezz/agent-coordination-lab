
"""Tests for plan approval management."""

from __future__ import annotations

import unittest

from coordinator.interaction.plan_approval import (
    DuplicatePlanApprovalError,
    PlanApprovalManager,
    PlanApprovalMismatchError,
    PlanApprovalNotFoundError,
)
from coordinator.plan import Plan, PlanOperation


class PlanApprovalManagerTests(unittest.TestCase):

    def setUp(self) -> None:
        self.manager = PlanApprovalManager()
        self.plan = Plan(
            plan_id="plan-001",
            operations=[
                PlanOperation(
                    id="read-source",
                    operation="extract_slide_content",
                    parameters={"input_path": "input.txt"},
                ),
                PlanOperation(
                    id="create-slide",
                    operation="create_slide_from_text",
                    parameters={
                        "content": {"$ref": "read-source.content"},
                        "output_path": "output.pptx",
                    },
                ),
            ],
        )

    def test_approve_registers_approval(self) -> None:
        approval = self.manager.approve("request-001", self.plan)

        self.assertEqual(approval.request_id, "request-001")
        self.assertEqual(approval.plan_id, "plan-001")
        self.assertEqual(approval.approved_revision, 1)
        self.assertEqual(len(approval.digest), 64)
        self.assertEqual(
            self.manager.get_approval("request-001"),
            approval,
        )

    def test_approve_rejects_duplicate_approval(self) -> None:
        self.manager.approve("request-001", self.plan)

        with self.assertRaises(DuplicatePlanApprovalError):
            self.manager.approve("request-001", self.plan)

    def test_verify_accepts_unchanged_plan(self) -> None:
        self.manager.approve("request-001", self.plan)

        self.assertTrue(
            self.manager.verify("request-001", self.plan)
        )

    def test_verify_rejects_modified_parameters(self) -> None:
        self.manager.approve("request-001", self.plan)

        self.plan.operations[0].parameters["output_path"] = "changed.pptx"

        with self.assertRaises(PlanApprovalMismatchError):
            self.manager.verify("request-001", self.plan)

    def test_verify_rejects_modified_operation_order(self) -> None:
        self.plan.operations.append(
            PlanOperation(
                id="operation-2",
                operation="another_operation",
            )
        )

        self.manager.approve("request-001", self.plan)

        self.plan.operations.reverse()

        with self.assertRaises(PlanApprovalMismatchError):
            self.manager.verify("request-001", self.plan)

    def test_original_mutation_does_not_change_approved_snapshot(self) -> None:
        self.manager.approve("request-001", self.plan)

        self.plan.operations[0].parameters["output_path"] = "changed.pptx"

        approved_plan = self.manager.get_approved_plan("request-001")

        self.assertEqual(
            approved_plan.operations[0].parameters["output_path"],
            "output.pptx",
        )

    def test_returned_approved_plan_is_independent(self) -> None:
        self.manager.approve("request-001", self.plan)

        approved_plan = self.manager.get_approved_plan("request-001")
        approved_plan.operations[0].parameters["output_path"] = "changed.pptx"

        another_copy = self.manager.get_approved_plan("request-001")

        self.assertEqual(
            another_copy.operations[0].parameters["output_path"],
            "output.pptx",
        )

    def test_verify_rejects_different_plan_id(self) -> None:
        self.manager.approve("request-001", self.plan)

        other_plan = Plan(
            plan_id="plan-002",
            operations=self.plan.operations,
        )

        with self.assertRaises(PlanApprovalMismatchError):
            self.manager.verify("request-001", other_plan)

    def test_verify_rejects_missing_approval(self) -> None:
        with self.assertRaises(PlanApprovalNotFoundError):
            self.manager.verify("request-001", self.plan)

    def test_get_approved_plan_rejects_missing_approval(self) -> None:
        with self.assertRaises(PlanApprovalNotFoundError):
            self.manager.get_approved_plan("request-001")

    def test_digest_is_deterministic_regardless_of_dict_key_order(self) -> None:
        first = Plan(
            plan_id="plan-001",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="test",
                    parameters={"a": 1, "b": 2},
                )
            ],
        )

        second = Plan(
            plan_id="plan-001",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="test",
                    parameters={"b": 2, "a": 1},
                )
            ],
        )

        first_approval = self.manager.approve("request-001", first)
        second_approval = PlanApprovalManager().approve(
            "request-002",
            second,
        )

        self.assertEqual(first_approval.digest, second_approval.digest)

    def test_approve_rejects_non_json_values(self) -> None:
        invalid_plan = Plan(
            plan_id="plan-001",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="test",
                    parameters={"invalid": object()},
                )
            ],
        )

        with self.assertRaises(TypeError):
            self.manager.approve("request-001", invalid_plan)

    def test_approve_rejects_nan(self) -> None:
        invalid_plan = Plan(
            plan_id="plan-001",
            operations=[
                PlanOperation(
                    id="operation-1",
                    operation="test",
                    parameters={"invalid": float("nan")},
                )
            ],
        )

        with self.assertRaises(ValueError):
            self.manager.approve("request-001", invalid_plan)


if __name__ == "__main__":
    unittest.main()
