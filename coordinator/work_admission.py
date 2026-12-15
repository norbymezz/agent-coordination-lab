"""Restricted admission capabilities for Executor and stage collaborators."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import TypeVar
from uuid import uuid4

from coordinator.execution_control import (
    ExecutionControl,
    WorkAdmissionResult,
    WorkKind,
    WorkPermit,
)

_ALLOWED_CHILD_KINDS = frozenset({
    "authorization_evaluation",
    "condition_evaluation",
    "availability_probe",
    "consent",
    "invocation",
    "verification",
})
_GATE_TOKEN = object()

_T = TypeVar("_T")


class WorkAdmissionRejected(RuntimeError):
    """A child unit could not be admitted or started by the Executor gate."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class WorkAdmissionRunner:
    """Executor-owned bridge that admits, starts, runs, and completes one child unit.

    Collaborators receive this narrow operation capability, never either gate.
    The callback is invoked only after the root gate has successfully committed
    the child's effective start.
    """

    __slots__ = ("__root_gate", "__stage_gate", "__sealed")

    def __setattr__(self, name, value):
        if getattr(self, "_WorkAdmissionRunner__sealed", False):
            raise AttributeError("WorkAdmissionRunner capabilities are immutable.")
        object.__setattr__(self, name, value)

    def __init__(
        self,
        root_gate: "WorkAdmissionGate",
        stage_gate: "WorkAdmissionGate",
    ) -> None:
        if not isinstance(root_gate, WorkAdmissionGate) or not root_gate.is_executor_gate:
            raise TypeError("root_gate must be an Executor admission gate.")
        if not isinstance(stage_gate, WorkAdmissionGate) or stage_gate.is_executor_gate:
            raise TypeError("stage_gate must be a stage-scoped admission gate.")
        self.__root_gate = root_gate
        self.__stage_gate = stage_gate
        self.__sealed = True

    def run(
        self,
        work_kind: WorkKind,
        work_id: str,
        callback: Callable[[], _T],
    ) -> _T:
        if not callable(callback):
            raise TypeError("callback must be callable.")
        if not isinstance(work_id, str) or not work_id.strip():
            raise ValueError("work_id must be a non-empty string.")
        admission_id = f"child-{uuid4().hex}"
        admission = self.__stage_gate.admit_child_work(
            admission_id=admission_id,
            work_id=work_id,
            work_kind=work_kind,
        )
        if not admission.accepted or admission.permit is None:
            raise WorkAdmissionRejected(admission.reason or "child_work_admission_rejected")

        permit = admission.permit
        started = self.__root_gate.start_child_work(permit)
        if not started.accepted:
            completed = self.__stage_gate.complete_child_work(permit)
            if not completed.accepted:
                raise WorkAdmissionRejected(
                    completed.reason or "child_work_completion_rejected"
                )
            raise WorkAdmissionRejected(started.reason or "child_work_start_rejected")

        try:
            return callback()
        finally:
            completed = self.__stage_gate.complete_child_work(permit)
            if not completed.accepted:
                raise WorkAdmissionRejected(
                    completed.reason or "child_work_completion_rejected"
                )


class WorkAdmissionGate:
    """A restricted capability; instances are either Executor-root or stage-scoped."""

    __slots__ = ("__control", "__stage_permit", "__allowed_kinds", "__executor", "__sealed")

    def __init_subclass__(cls, **kwargs):
        raise TypeError("WorkAdmissionGate cannot be subclassed.")

    def __setattr__(self, name, value):
        if getattr(self, "_WorkAdmissionGate__sealed", False):
            raise AttributeError("WorkAdmissionGate capabilities are immutable.")
        object.__setattr__(self, name, value)

    def __init__(
        self,
        control: ExecutionControl,
        *,
        stage_permit: WorkPermit | None,
        allowed_kinds: frozenset[str],
        executor: bool,
        _token: object,
    ) -> None:
        if _token is not _GATE_TOKEN:
            raise TypeError("WorkAdmissionGate instances must be created by the capability factory.")
        if not isinstance(control, ExecutionControl):
            raise TypeError("control must be an ExecutionControl.")
        self.__control = control
        self.__stage_permit = stage_permit
        self.__allowed_kinds = allowed_kinds
        self.__executor = executor
        self.__sealed = True

    @property
    def is_executor_gate(self) -> bool:
        """Whether this is the root capability reserved for Executor."""
        return self.__executor

    def admit_stage(
        self, *, admission_id: str, work_id: str, plan_operation_id: str,
    ) -> WorkAdmissionResult:
        if not self.__executor:
            raise PermissionError("A stage-scoped gate cannot admit plan stages.")
        return self.__control.admit_stage(
            admission_id=admission_id,
            work_id=work_id,
            plan_operation_id=plan_operation_id,
        )

    def scope_stage(
        self, permit: WorkPermit, *, allowed_work_kinds: Iterable[WorkKind],
    ) -> WorkAdmissionGate:
        if not self.__executor:
            raise PermissionError("A stage-scoped gate cannot create another gate.")
        if self.__control._permit_validation_reason(permit) is not None:
            raise ValueError("permit is not valid for this execution.")
        if self.__control.state not in {"active", "cancellation_pending"}:
            raise ValueError("A stage gate cannot be issued after interruption or closure.")
        admission = self.__control.admissions[permit.admission_id]
        if admission.work_kind != "stage" or admission.status not in {"admitted", "started"}:
            raise ValueError("permit must identify an active plan-stage admission.")
        kinds = frozenset(allowed_work_kinds)
        if not kinds or not kinds.issubset(_ALLOWED_CHILD_KINDS):
            raise ValueError("allowed_work_kinds must be a non-empty subset of child work kinds.")
        return WorkAdmissionGate(
            self.__control,
            stage_permit=permit,
            allowed_kinds=kinds,
            executor=False,
            _token=_GATE_TOKEN,
        )

    def admit_child_work(
        self, *, admission_id: str, work_id: str, work_kind: WorkKind,
    ) -> WorkAdmissionResult:
        if self.__executor or self.__stage_permit is None:
            raise PermissionError("The Executor gate does not admit child work directly.")
        if work_kind not in self.__allowed_kinds:
            raise PermissionError("This gate does not grant the requested child work kind.")
        return self.__control.admit_child_work(
            admission_id=admission_id,
            work_id=work_id,
            work_kind=work_kind,
            stage_admission_id=self.__stage_permit.admission_id,
            plan_operation_id=self.__stage_permit.plan_operation_id,
        )

    def start_stage(self, permit: WorkPermit) -> WorkAdmissionResult:
        if not self.__executor:
            raise PermissionError("A stage-scoped gate cannot start a plan stage.")
        if not isinstance(permit, WorkPermit) or permit.work_kind != "stage":
            raise ValueError("permit must identify a plan-stage admission.")
        return self.__control.start_work(permit)

    def start_child_work(self, permit: WorkPermit) -> WorkAdmissionResult:
        if not self.__executor:
            raise PermissionError("Only the Executor gate can start child work.")
        if (
            not isinstance(permit, WorkPermit)
            or permit.work_kind not in _ALLOWED_CHILD_KINDS
            or permit.stage_admission_id is None
        ):
            raise ValueError("permit must identify admitted child work.")
        return self.__control.start_work(permit)

    def complete_stage(self, permit: WorkPermit) -> WorkAdmissionResult:
        if not self.__executor:
            raise PermissionError("A stage-scoped gate cannot complete a plan stage.")
        if not isinstance(permit, WorkPermit) or permit.work_kind != "stage":
            raise ValueError("permit must identify a plan-stage admission.")
        return self.__control.complete_admission(permit)

    def complete_child_work(self, permit: WorkPermit) -> WorkAdmissionResult:
        if self.__executor or self.__stage_permit is None:
            raise PermissionError("The Executor gate does not complete child work.")
        if (
            not isinstance(permit, WorkPermit)
            or permit.work_kind not in self.__allowed_kinds
            or permit.stage_admission_id != self.__stage_permit.admission_id
        ):
            raise ValueError("permit does not belong to this stage-scoped gate.")
        return self.__control.complete_admission(permit)


def create_executor_admission_gate(control: ExecutionControl) -> WorkAdmissionGate:
    """Create the sole root admission capability for an Executor."""
    if not isinstance(control, ExecutionControl):
        raise TypeError("control must be an ExecutionControl.")
    return WorkAdmissionGate(
        control,
        stage_permit=None,
        allowed_kinds=frozenset(),
        executor=True,
        _token=_GATE_TOKEN,
    )



def execute_child_work(
    runner: WorkAdmissionRunner | None,
    work_kind: WorkKind,
    work_id: str,
    callback: Callable[[], _T],
) -> _T:
    """Execute directly for legacy callers or through an Executor-owned runner."""
    if runner is None:
        return callback()
    if not isinstance(runner, WorkAdmissionRunner):
        raise TypeError("work_runner must be a WorkAdmissionRunner or None.")
    return runner.run(work_kind, work_id, callback)



def create_stage_work_runner(
    root_gate: WorkAdmissionGate,
    stage_permit: WorkPermit,
    *,
    allowed_work_kinds: Iterable[WorkKind],
) -> WorkAdmissionRunner:
    """Create the scoped child-work runner for one admitted plan stage."""
    if not isinstance(root_gate, WorkAdmissionGate) or not root_gate.is_executor_gate:
        raise TypeError("root_gate must be an Executor admission gate.")
    if not isinstance(stage_permit, WorkPermit) or stage_permit.work_kind != "stage":
        raise TypeError("stage_permit must identify a plan-stage admission.")
    kinds = frozenset(allowed_work_kinds)
    if not kinds or not kinds.issubset(_ALLOWED_CHILD_KINDS):
        raise ValueError("allowed_work_kinds must be a non-empty subset of child work kinds.")
    stage_gate = root_gate.scope_stage(
        stage_permit,
        allowed_work_kinds=kinds,
    )
    return WorkAdmissionRunner(root_gate, stage_gate)
