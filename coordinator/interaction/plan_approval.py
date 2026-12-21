
"""In-memory approval management for execution plans."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from coordinator.interaction.models import (
    PlanApproval,
    PlanRevision,
)
from coordinator.plan import Plan, PlanOperation


class PlanApprovalError(Exception):
    """Base exception for plan approval errors."""


class DuplicatePlanApprovalError(PlanApprovalError):
    """Raised when a request already has an approval."""


class PlanApprovalNotFoundError(PlanApprovalError):
    """Raised when no approval exists for a request."""


class PlanApprovalMismatchError(PlanApprovalError):
    """Raised when a plan does not match its approved version."""


@dataclass(frozen=True, slots=True)
class _ApprovedPlan:
    """Internal snapshot of an approved plan."""

    approval: PlanApproval
    plan: Plan


class PlanApprovalManager:
    """Register and verify explicit approvals of execution plans."""

    def __init__(self) -> None:
        self._approved_plans: dict[str, _ApprovedPlan] = {}

    def approve(self, request_id: str, plan: Plan) -> PlanApproval:
        """Register approval and retain an independent plan snapshot."""

        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string.")

        if not isinstance(plan, Plan):
            raise TypeError("plan must be a Plan.")

        if request_id in self._approved_plans:
            raise DuplicatePlanApprovalError(
                f"Request {request_id!r} already has an approval."
            )

        snapshot = copy.deepcopy(plan)
        revision = self._build_revision(snapshot)

        approval = PlanApproval(
            request_id=request_id,
            plan_id=revision.plan_id,
            approved_revision=revision.revision,
            digest=revision.digest,
        )

        self._approved_plans[request_id] = _ApprovedPlan(
            approval=approval,
            plan=snapshot,
        )

        return approval

    def get_approval(self, request_id: str) -> PlanApproval | None:
        """Return the approval for a request, if one exists."""

        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string.")

        approved = self._approved_plans.get(request_id)
        return approved.approval if approved is not None else None

    def revoke(self, request_id: str) -> bool:
        """Remove a previously registered approval, if any."""

        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string.")

        return self._approved_plans.pop(request_id, None) is not None

    def verify(self, request_id: str, plan: Plan) -> bool:
        """Verify that a plan still matches the approved snapshot."""

        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string.")

        approved = self._approved_plans.get(request_id)
        if approved is None:
            raise PlanApprovalNotFoundError(
                f"No approval exists for request {request_id!r}."
            )

        if not isinstance(plan, Plan):
            raise TypeError("plan must be a Plan.")

        try:
            current_revision = self._build_revision(plan)
        except (TypeError, ValueError) as exc:
            raise PlanApprovalMismatchError(
                "The current plan is not valid for approval verification."
            ) from exc

        approval = approved.approval

        if (
            current_revision.plan_id != approval.plan_id
            or current_revision.revision != approval.approved_revision
            or current_revision.digest != approval.digest
        ):
            raise PlanApprovalMismatchError(
                "The current plan does not match the approved revision."
            )

        return True

    def get_approved_plan(self, request_id: str) -> Plan:
        """Return an independent copy of the approved plan."""

        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string.")

        approved = self._approved_plans.get(request_id)
        if approved is None:
            raise PlanApprovalNotFoundError(
                f"No approval exists for request {request_id!r}."
            )

        return copy.deepcopy(approved.plan)

    @staticmethod
    def _build_revision(plan: Plan) -> PlanRevision:
        """Build revision 1 using a deterministic SHA-256 digest."""

        payload = PlanApprovalManager._plan_payload(plan)

        canonical_json = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )

        digest = hashlib.sha256(
            canonical_json.encode("utf-8")
        ).hexdigest()

        return PlanRevision(
            plan_id=plan.plan_id,
            revision=1,
            digest=digest,
        )

    @staticmethod
    def _plan_payload(plan: Plan) -> dict[str, Any]:
        """Convert a plan into its canonical JSON-compatible structure."""

        if not isinstance(plan.plan_id, str) or not plan.plan_id.strip():
            raise ValueError("plan.plan_id must be a non-empty string.")

        if not isinstance(plan.operations, list):
            raise TypeError("plan.operations must be a list.")

        operations: list[dict[str, Any]] = []

        for operation in plan.operations:
            if not isinstance(operation, PlanOperation):
                raise TypeError(
                    "Every plan operation must be a PlanOperation."
                )

            if not isinstance(operation.id, str) or not operation.id.strip():
                raise ValueError(
                    "Operation id must be a non-empty string."
                )

            if (
                not isinstance(operation.operation, str)
                or not operation.operation.strip()
            ):
                raise ValueError(
                    "Operation name must be a non-empty string."
                )

            if not isinstance(operation.parameters, dict):
                raise TypeError(
                    "Operation parameters must be a dictionary."
                )

            operations.append({
                "id": operation.id,
                "operation": operation.operation,
                "parameters": operation.parameters,
            })

        return {
            "plan_id": plan.plan_id,
            "operations": operations,
        }
