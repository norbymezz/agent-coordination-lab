"""Typed outcomes used when post-interruption obligations are finalized."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

FollowUpCategory = Literal["readiness", "execution", "verification"]
FollowUpStatus = Literal["unknown", "indeterminate", "not_verifiable"]
FollowUpWorkKind = Literal[
    "authorization_evaluation",
    "condition_evaluation",
    "availability_probe",
    "invocation",
    "verification",
]

_READINESS_KINDS = frozenset({
    "authorization_evaluation",
    "condition_evaluation",
    "availability_probe",
})


@dataclass(frozen=True, slots=True)
class FollowUpResolution:
    """Immutable, correlated finalization of one unresolved interruption obligation."""

    category: FollowUpCategory
    plan_operation_id: str
    work_kind: FollowUpWorkKind
    status: FollowUpStatus
    finalized_at: datetime
    admission_id: str | None = None
    work_id: str | None = None
    reason: Literal["follow_up_deadline_expired", "interrupted_without_follow_up"] = "follow_up_deadline_expired"

    def __post_init__(self) -> None:
        if self.category not in {"readiness", "execution", "verification"}:
            raise ValueError("Unsupported follow-up category.")
        if not isinstance(self.plan_operation_id, str) or not self.plan_operation_id.strip():
            raise ValueError("plan_operation_id must be a non-empty string.")
        if self.work_kind not in {
            "authorization_evaluation", "condition_evaluation",
            "availability_probe", "invocation", "verification",
        }:
            raise ValueError("Unsupported follow-up work kind.")
        expected = {
            "readiness": ("unknown", _READINESS_KINDS),
            "execution": ("indeterminate", frozenset({"invocation"})),
            "verification": ("not_verifiable", frozenset({"verification"})),
        }[self.category]
        if self.status != expected[0] or self.work_kind not in expected[1]:
            raise ValueError("Follow-up category, work kind, and terminal status are inconsistent.")
        if not isinstance(self.finalized_at, datetime) or self.finalized_at.tzinfo is None or self.finalized_at.utcoffset() is None:
            raise ValueError("finalized_at must be a timezone-aware datetime.")
        if self.admission_id is not None and (not isinstance(self.admission_id, str) or not self.admission_id.strip()):
            raise ValueError("admission_id must be a non-empty string or None.")
        if self.work_id is not None and (not isinstance(self.work_id, str) or not self.work_id.strip()):
            raise ValueError("work_id must be a non-empty string or None.")
        if (self.admission_id is None) != (self.work_id is None):
            raise ValueError("admission_id and work_id must be supplied together.")
        if self.category in {"readiness", "execution"} and self.admission_id is None:
            raise ValueError("Readiness and execution resolutions require an admission identity.")
        if self.reason not in {"follow_up_deadline_expired", "interrupted_without_follow_up"}:
            raise ValueError("Unsupported interruption resolution reason.")
