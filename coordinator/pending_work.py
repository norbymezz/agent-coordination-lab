"""Pure detection of unresolved work at the interruption boundary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from coordinator.execution_control import (
    ExecutionControlSnapshot,
    WorkAdmission,
)
from coordinator.execution_record import ExecutionRecordView

PendingWorkCategory = Literal["readiness", "execution", "verification"]

_READINESS_RESULT_FIELDS = {
    "authorization_evaluation": "authorization_results",
    "consent": "authorization_results",
    "condition_evaluation": "precondition_results",
    "availability_probe": "availability_results",
}
_DISPATCHED_STATUSES = frozenset({"running", "succeeded", "failed", "indeterminate"})


@dataclass(frozen=True, slots=True)
class PendingWorkItem:
    """One unresolved unit or obligation, linked to its admission when available."""

    category: PendingWorkCategory
    plan_operation_id: str
    work_kind: str
    admission_id: str | None = None
    work_id: str | None = None
    stage_admission_id: str | None = None
    admission_status: str | None = None
    started_sequence: int | None = None


@dataclass(frozen=True, slots=True)
class PendingWorkSnapshot:
    """Immutable, deterministic inventory of work unresolved at one snapshot."""

    run_id: str
    items: tuple[PendingWorkItem, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.run_id, str) or not self.run_id.strip():
            raise ValueError("run_id must be a non-empty string.")
        items = tuple(self.items)
        if any(not isinstance(item, PendingWorkItem) for item in items):
            raise TypeError("items must contain PendingWorkItem values.")
        object.__setattr__(self, "items", items)

    @property
    def readiness(self) -> tuple[PendingWorkItem, ...]:
        return tuple(item for item in self.items if item.category == "readiness")

    @property
    def execution(self) -> tuple[PendingWorkItem, ...]:
        return tuple(item for item in self.items if item.category == "execution")

    @property
    def verification(self) -> tuple[PendingWorkItem, ...]:
        return tuple(item for item in self.items if item.category == "verification")

    @property
    def is_empty(self) -> bool:
        return not self.items


def detect_pending_work(
    control: ExecutionControlSnapshot,
    record: ExecutionRecordView,
) -> PendingWorkSnapshot:
    """Detect unresolved work using coherent immutable snapshots only.

    The control event proves effective start. The execution record remains the
    authority for whether invocation dispatch began. Stage results are currently
    operation-scoped aggregates, so they resolve readiness admissions of the
    corresponding kind for that operation.
    """
    if not isinstance(control, ExecutionControlSnapshot):
        raise TypeError("control must be an ExecutionControlSnapshot.")
    if not isinstance(record, ExecutionRecordView):
        raise TypeError("record must be an ExecutionRecordView.")
    if control.run_id != record.run_id:
        raise ValueError("Control and execution record snapshots belong to different runs.")
    if control.state.state != "interrupted":
        raise ValueError("Pending work can only be detected after interruption acknowledgement.")
    if control.state.scope_closed or record.finished_at is not None:
        return PendingWorkSnapshot(run_id=control.run_id, items=())

    admissions = control.state.admissions
    starts: dict[str, int] = {}
    for event in control.events:
        if event.event_type != "work_started":
            continue
        admission_id = event.data.get("admission_id")
        work_id = event.data.get("work_id")
        work_kind = event.data.get("work_kind")
        admission = admissions.get(admission_id)
        if admission is None or (
            admission.work_id != work_id or admission.work_kind != work_kind
        ):
            raise ValueError("A work_started event does not match its canonical admission.")
        if admission_id in starts:
            raise ValueError("A work admission has more than one work_started event.")
        starts[admission_id] = event.sequence

    stage_results = {
        "authorization_results": {
            item.plan_operation_id for item in record.authorization_results
        },
        "precondition_results": {
            item.plan_operation_id for item in record.precondition_results
        },
        "availability_results": {
            item.plan_operation_id for item in record.availability_results
        },
    }

    pending: list[PendingWorkItem] = []

    for admission in admissions.values():
        if admission.work_kind not in _READINESS_RESULT_FIELDS:
            continue
        if admission.status != "started" or admission.admission_id not in starts:
            continue
        result_field = _READINESS_RESULT_FIELDS[admission.work_kind]
        if admission.plan_operation_id in stage_results[result_field]:
            continue
        pending.append(
            PendingWorkItem(
                category="readiness",
                plan_operation_id=admission.plan_operation_id,
                work_kind=admission.work_kind,
                admission_id=admission.admission_id,
                work_id=admission.work_id,
                stage_admission_id=admission.stage_admission_id,
                admission_status=admission.status,
                started_sequence=starts[admission.admission_id],
            )
        )

    operation_results = {
        item.plan_operation_id: item for item in record.operation_results
    }
    invocation_admissions: dict[str, list[WorkAdmission]] = {}
    verification_admissions: dict[str, list[WorkAdmission]] = {}
    for admission in admissions.values():
        if admission.work_kind == "invocation":
            invocation_admissions.setdefault(admission.plan_operation_id, []).append(admission)
        elif admission.work_kind == "verification" and admission.status != "completed":
            verification_admissions.setdefault(admission.plan_operation_id, []).append(admission)

    for operation_id, operation in operation_results.items():
        if operation.execution_status == "running":
            matching = [
                item for item in invocation_admissions.get(operation_id, ())
                if item.admission_id in starts
            ]
            if len(matching) != 1:
                raise ValueError(
                    "A running operation must have exactly one correlatable started invocation admission."
                )
            admission = matching[0]
            if admission.status != "started":
                raise ValueError(
                    "A running operation has an invocation admission that is not active."
                )
            pending.append(
                PendingWorkItem(
                    category="execution",
                    plan_operation_id=operation_id,
                    work_kind="invocation",
                    admission_id=admission.admission_id,
                    work_id=admission.work_id,
                    stage_admission_id=admission.stage_admission_id,
                    admission_status=admission.status,
                    started_sequence=starts[admission.admission_id],
                )
            )

    verification_results = {
        item.plan_operation_id for item in record.verification_results
    }
    for operation_id, operation in operation_results.items():
        if (
            operation.execution_status not in _DISPATCHED_STATUSES
            or operation_id in verification_results
        ):
            continue
        matching = verification_admissions.get(operation_id, ())
        if len(matching) > 1:
            raise ValueError(
                "An operation has more than one verification admission."
            )
        admission = matching[0] if matching else None
        pending.append(
            PendingWorkItem(
                category="verification",
                plan_operation_id=operation_id,
                work_kind="verification",
                admission_id=admission.admission_id if admission else None,
                work_id=admission.work_id if admission else None,
                stage_admission_id=admission.stage_admission_id if admission else None,
                admission_status=admission.status if admission else None,
                started_sequence=starts.get(admission.admission_id) if admission else None,
            )
        )

    category_order = {"readiness": 0, "execution": 1, "verification": 2}
    pending.sort(
        key=lambda item: (
            category_order[item.category],
            item.plan_operation_id,
            item.started_sequence if item.started_sequence is not None else 0,
            item.admission_id or "",
        )
    )
    return PendingWorkSnapshot(run_id=control.run_id, items=tuple(pending))
