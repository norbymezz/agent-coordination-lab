"""Authoritative per-run execution state and immutable read-only snapshots."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import datetime, timezone
from math import isfinite
from types import MappingProxyType
from typing import Any, Literal

from coordinator.plan import Plan
from coordinator.follow_up import FollowUpResolution
from coordinator.validator import ValidationIssue, ValidationResult
from coordinator.event_stream import (
    EventEmitter, EventSpecification, EventStream, EventStreamSnapshot, PreparationResult, PreparedTransition,
)

ExecutionStatus = Literal[
    "pending",
    "running",
    "success",
    "validation_failed",
    "authorization_failed",
    "precondition_failed",
    "availability_failed",
    "execution_failed",
    "verification_failed",
    "not_verifiable",
    "cancelled",
    "timed_out",
    "initialization_failed",
]
OperationExecutionStatus = Literal[
    "not_started", "running", "succeeded", "failed", "blocked", "indeterminate"
]
VerificationStatus = Literal["verified", "failed", "not_verifiable"]
StageName = Literal["authorization", "precondition", "availability"]

_TERMINAL_STATUSES = frozenset(
    {
        "success",
        "validation_failed",
        "authorization_failed",
        "precondition_failed",
        "availability_failed",
        "execution_failed",
        "verification_failed",
        "not_verifiable",
        "cancelled",
        "timed_out",
        "initialization_failed",
    }
)
_OPERATION_STATUSES = frozenset(
    {"not_started", "running", "succeeded", "failed", "blocked", "indeterminate"}
)
_VERIFICATION_STATUSES = frozenset({"verified", "failed", "not_verifiable"})
_STAGE_NAMES = frozenset({"authorization", "precondition", "availability"})


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_timestamp(value: datetime, field_name: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be a timezone-aware datetime.")


def _freeze(value: Any) -> Any:
    """Copy supported data into recursively immutable containers."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError("Non-finite numbers are not supported in execution data.")
        return value
    if isinstance(value, Mapping):
        frozen: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("Execution-data mapping keys must be strings.")
            frozen[key] = _freeze(item)
        return MappingProxyType(frozen)
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze(item) for item in value)
    raise TypeError(f"Unsupported execution-data value: {type(value).__name__}.")


def _is_deeply_immutable(value: Any) -> bool:
    """Check that a collaborator result cannot expose mutable nested state."""
    if value is None or isinstance(value, (str, bool, int, float, datetime)):
        return not isinstance(value, float) or isfinite(value)
    if isinstance(value, MappingProxyType):
        return all(
            isinstance(key, str) and _is_deeply_immutable(item)
            for key, item in value.items()
        )
    if isinstance(value, (tuple, frozenset)):
        return all(_is_deeply_immutable(item) for item in value)
    if is_dataclass(value) and getattr(type(value), "__dataclass_params__").frozen:
        return all(_is_deeply_immutable(getattr(value, item.name)) for item in fields(value))
    return False


@dataclass(frozen=True)
class ValidationResultSnapshot:
    """Immutable validation outcome retained by an execution record."""

    valid: bool
    errors: tuple[ValidationIssue, ...]
    warnings: tuple[ValidationIssue, ...]

    @classmethod
    def from_result(cls, result: ValidationResult) -> ValidationResultSnapshot:
        return cls(
            valid=result.valid,
            errors=tuple(result.errors),
            warnings=tuple(result.warnings),
        )


@dataclass(frozen=True)
class OperationResult:
    """Execution outcome for one occurrence of an operation in a plan."""

    plan_operation_id: str
    execution_status: OperationExecutionStatus = "not_started"
    data: Mapping[str, Any] = field(default_factory=dict)
    evidence: Mapping[str, Any] = field(default_factory=dict)
    error: str | None = None

    def __post_init__(self) -> None:
        if not self.plan_operation_id:
            raise ValueError("plan_operation_id must be non-empty.")
        if self.execution_status not in _OPERATION_STATUSES:
            raise ValueError(f"Unsupported operation execution status: {self.execution_status}.")
        if not isinstance(self.data, Mapping) or not isinstance(self.evidence, Mapping):
            raise TypeError("Operation data and evidence must be mappings.")
        if self.error is not None and not isinstance(self.error, str):
            raise TypeError("error must be a string or None.")
        object.__setattr__(self, "data", _freeze(self.data))
        object.__setattr__(self, "evidence", _freeze(self.evidence))


@dataclass(frozen=True)
class VerificationResult:
    """Independent verification conclusion for one dispatched operation."""

    plan_operation_id: str
    status: VerificationStatus
    evidence: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.plan_operation_id:
            raise ValueError("plan_operation_id must be non-empty.")
        if self.status not in _VERIFICATION_STATUSES:
            raise ValueError(f"Unsupported verification status: {self.status}.")
        if any(not isinstance(item, str) for item in (*self.evidence, *self.errors)):
            raise TypeError("Verification evidence and errors must contain strings.")
        object.__setattr__(self, "evidence", tuple(self.evidence))
        object.__setattr__(self, "errors", tuple(self.errors))


@dataclass(frozen=True, slots=True)
class ValidatedPlanOperation:
    """Immutable snapshot of one validated plan-operation occurrence."""

    id: str
    operation: str
    parameters: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id:
            raise ValueError("Validated plan operation id must be non-empty.")
        if not isinstance(self.operation, str) or not self.operation:
            raise ValueError("Validated plan operation name must be non-empty.")
        if not isinstance(self.parameters, Mapping):
            raise TypeError("Validated plan operation parameters must be a mapping.")
        object.__setattr__(self, "parameters", _freeze(self.parameters))


@dataclass(frozen=True, slots=True)
class ExecutionRecordState:
    """Complete immutable observable state for one execution record."""

    status: ExecutionStatus
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    validation_result: ValidationResultSnapshot | None = None
    validated_plan: tuple[ValidatedPlanOperation, ...] | None = None
    validated_plan_signature: tuple[object, ...] | None = None
    operation_ids: Mapping[str, str] = field(default_factory=dict)
    authorization_results: tuple[object, ...] = ()
    precondition_results: tuple[object, ...] = ()
    availability_results: tuple[object, ...] = ()
    operation_results: tuple[OperationResult, ...] = ()
    verification_results: tuple[VerificationResult, ...] = ()
    follow_up_resolutions: tuple[FollowUpResolution, ...] = ()
    follow_up_started_at: datetime | None = None
    follow_up_deadline: datetime | None = None

    def __post_init__(self) -> None:
        _validate_timestamp(self.created_at, "created_at")
        for name in (
            "started_at", "finished_at", "follow_up_started_at", "follow_up_deadline"
        ):
            value = getattr(self, name)
            if value is not None:
                _validate_timestamp(value, name)
        if not isinstance(self.status, str) or self.status not in {
            "pending", "running", *_TERMINAL_STATUSES
        }:
            raise ValueError(f"Unsupported execution status: {self.status}.")
        if self.validation_result is not None:
            if not isinstance(self.validation_result, ValidationResultSnapshot):
                raise TypeError(
                    "validation_result must be a ValidationResultSnapshot or None."
                )
            if not _is_deeply_immutable(self.validation_result):
                raise TypeError("validation_result must be deeply immutable.")
        if self.validated_plan is not None:
            plan = tuple(self.validated_plan)
            if any(not isinstance(item, ValidatedPlanOperation) for item in plan):
                raise TypeError("validated_plan must contain ValidatedPlanOperation values.")
            object.__setattr__(self, "validated_plan", plan)
        if self.validated_plan_signature is not None:
            signature = tuple(self.validated_plan_signature)
            if not _is_deeply_immutable(signature):
                raise TypeError("validated_plan_signature must be deeply immutable.")
            object.__setattr__(self, "validated_plan_signature", signature)
        if not isinstance(self.operation_ids, Mapping):
            raise TypeError("operation_ids must be a mapping.")
        operation_ids = dict(self.operation_ids)
        if any(
            not isinstance(key, str) or not key
            or not isinstance(value, str) or not value
            for key, value in operation_ids.items()
        ):
            raise ValueError("operation_ids must map non-empty strings to non-empty strings.")
        object.__setattr__(self, "operation_ids", MappingProxyType(operation_ids))
        for name in (
            "authorization_results", "precondition_results", "availability_results",
            "operation_results", "verification_results", "follow_up_resolutions",
        ):
            values = tuple(getattr(self, name))
            if not all(_is_deeply_immutable(item) for item in values):
                raise TypeError(f"{name} must contain deeply immutable values.")
            object.__setattr__(self, name, values)
        if any(not isinstance(item, OperationResult) for item in self.operation_results):
            raise TypeError("operation_results must contain OperationResult values.")
        if any(not isinstance(item, VerificationResult) for item in self.verification_results):
            raise TypeError("verification_results must contain VerificationResult values.")
        if any(not isinstance(item, FollowUpResolution) for item in self.follow_up_resolutions):
            raise TypeError("follow_up_resolutions must contain FollowUpResolution values.")


@dataclass(frozen=True)
class ExecutionEvent:
    """One sequenced lifecycle event in an execution."""

    sequence: int
    timestamp: datetime
    event_type: str
    plan_operation_id: str | None = None
    operation_id: str | None = None
    implementation_id: str | None = None
    data: Mapping[str, Any] = field(default_factory=dict)
    _canonical_event: Any = field(default=None, repr=False, compare=False)

    @property
    def canonical_event(self) -> Any:
        return self._canonical_event

    @property
    def run_id(self) -> str | None:
        return self._canonical_event.run_id if self._canonical_event is not None else None

    def __post_init__(self) -> None:
        if self.sequence < 1:
            raise ValueError("Event sequence must be positive.")
        _validate_timestamp(self.timestamp, "timestamp")
        if not self.event_type:
            raise ValueError("event_type must be non-empty.")
        if not isinstance(self.data, Mapping):
            raise TypeError("Event data must be a mapping.")
        object.__setattr__(self, "data", _freeze(self.data))


@dataclass(frozen=True)
class ExecutionRecordView:
    """Immutable snapshot exposed to execution-record consumers."""

    run_id: str
    plan_id: str
    status: ExecutionStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    validation_result: ValidationResultSnapshot | None
    authorization_results: tuple[object, ...]
    precondition_results: tuple[object, ...]
    availability_results: tuple[object, ...]
    operation_results: tuple[OperationResult, ...]
    verification_results: tuple[VerificationResult, ...]
    events: tuple[ExecutionEvent, ...]
    follow_up_started_at: datetime | None
    follow_up_deadline: datetime | None
    follow_up_resolutions: tuple[FollowUpResolution, ...] = ()


class _ExecutionRecordDraft:
    """Mutable-while-open authoritative record for a single plan execution.

    Only the coordinator's Executor should call the recording methods. The
    public properties and view() method expose immutable snapshots.
    """

    def __init__(
        self,
        *,
        run_id: str,
        plan_id: str,
        created_at: datetime | None = None,
    ) -> None:
        if not run_id:
            raise ValueError("run_id must be non-empty.")
        if not plan_id:
            raise ValueError("plan_id must be non-empty.")
        timestamp = created_at or self._clock()
        _validate_timestamp(timestamp, "created_at")

        self._run_id = run_id
        self._plan_id = plan_id
        self._status: ExecutionStatus = "pending"
        self._created_at = timestamp
        self._started_at: datetime | None = None
        self._finished_at: datetime | None = None
        self._validation_result: ValidationResultSnapshot | None = None
        self._validated_plan: tuple[ValidatedPlanOperation, ...] | None = None
        self._validated_plan_signature: tuple[object, ...] | None = None
        self._operation_ids: dict[str, str] = {}
        self._authorization_results: list[object] = []
        self._precondition_results: list[object] = []
        self._availability_results: list[object] = []
        self._operation_results: list[OperationResult] = []
        self._verification_results: list[VerificationResult] = []
        self._follow_up_resolutions: list[FollowUpResolution] = []
        self._events: list[ExecutionEvent] = []
        self._follow_up_started_at: datetime | None = None
        self._follow_up_deadline: datetime | None = None
        self._append_event("record_created", timestamp)

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def plan_id(self) -> str:
        return self._plan_id

    @property
    def status(self) -> ExecutionStatus:
        return self._status

    @property
    def created_at(self) -> datetime:
        return self._created_at

    @property
    def started_at(self) -> datetime | None:
        return self._started_at

    @property
    def finished_at(self) -> datetime | None:
        return self._finished_at

    @property
    def validation_result(self) -> ValidationResultSnapshot | None:
        return self._validation_result

    @property
    def authorization_results(self) -> tuple[object, ...]:
        return tuple(self._authorization_results)

    @property
    def precondition_results(self) -> tuple[object, ...]:
        return tuple(self._precondition_results)

    @property
    def availability_results(self) -> tuple[object, ...]:
        return tuple(self._availability_results)

    @property
    def operation_results(self) -> tuple[OperationResult, ...]:
        return tuple(self._operation_results)

    @property
    def verification_results(self) -> tuple[VerificationResult, ...]:
        return tuple(self._verification_results)

    @property
    def events(self) -> tuple[ExecutionEvent, ...]:
        return tuple(self._events)

    @property
    def follow_up_resolutions(self) -> tuple[FollowUpResolution, ...]:
        return self._current().follow_up_resolutions

    @property
    def follow_up_started_at(self) -> datetime | None:
        return self._follow_up_started_at

    @property
    def follow_up_deadline(self) -> datetime | None:
        return self._follow_up_deadline

    @property
    def is_closed(self) -> bool:
        return self._finished_at is not None

    def record_event(
        self,
        event_type: str,
        *,
        timestamp: datetime | None = None,
        plan_operation_id: str | None = None,
        operation_id: str | None = None,
        implementation_id: str | None = None,
        data: Mapping[str, Any] | None = None,
    ) -> None:
        """Append a coordinator lifecycle event while the record is open."""
        self._ensure_open()
        if not event_type or event_type in {"record_created", "execution_closed"}:
            raise ValueError("event_type must be a non-reserved non-empty value.")
        if plan_operation_id is not None:
            self._require_operation(plan_operation_id)
            expected_operation_id = self._operation_ids[plan_operation_id]
            if operation_id is not None and operation_id != expected_operation_id:
                raise ValueError("Event operation_id does not match the plan.")
            operation_id = expected_operation_id
        elif operation_id is not None:
            raise ValueError("operation_id requires plan_operation_id.")
        when = timestamp or self._clock()
        _validate_timestamp(when, "timestamp")
        if self._status == "running":
            self._ensure_not_before_start(when)
        self._append_event(
            event_type,
            when,
            plan_operation_id=plan_operation_id,
            operation_id=operation_id,
            implementation_id=implementation_id,
            data=data,
        )

    def record_validation_result(
        self,
        result: ValidationResult,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        self._ensure_open()
        if self._status != "pending":
            raise RuntimeError("Plan validation can only be recorded while pending.")
        if self._validation_result is not None:
            raise RuntimeError("A validation result has already been recorded.")
        when = timestamp or self._clock()
        _validate_timestamp(when, "timestamp")
        self._ensure_not_before_creation(when)
        self._validation_result = ValidationResultSnapshot.from_result(result)
        self._validated_plan = (
            tuple(
                ValidatedPlanOperation(
                    id=operation.id,
                    operation=operation.operation,
                    parameters=operation.parameters,
                )
                for operation in result.plan.operations
            )
            if result.valid and result.plan is not None
            else None
        )
        self._validated_plan_signature = (
            self._plan_signature(result.plan) if result.valid and result.plan is not None else None
        )
        self._append_event(
            "plan_validation_completed",
            when,
            data={"valid": result.valid, "error_count": len(result.errors)},
        )
        if not result.valid:
            self._close("validation_failed", when)

    def start(
        self,
        plan: Plan,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        self._ensure_open()
        if self._status != "pending":
            raise RuntimeError("Only a pending execution record can start.")
        if self._validation_result is None or not self._validation_result.valid:
            raise RuntimeError("A successful validation result is required before start.")
        if plan.plan_id != self._plan_id:
            raise ValueError("The plan_id does not match this execution record.")
        if self._validated_plan is None:
            raise RuntimeError("A validated plan snapshot is required before start.")
        if self._plan_signature(plan) != self._validated_plan_signature:
            raise ValueError("The validated plan was modified before execution started.")
        if not plan.operations:
            raise ValueError("A validated plan must contain at least one operation.")

        when = timestamp or self._clock()
        _validate_timestamp(when, "timestamp")
        self._ensure_not_before_creation(when)
        self._started_at = when
        self._operation_ids = {
            operation.id: operation.operation for operation in plan.operations
        }
        self._operation_results = [
            OperationResult(plan_operation_id=operation.id)
            for operation in plan.operations
        ]
        self._status = "running"
        self._append_event("execution_started", when, data={"operation_count": len(plan.operations)})

    def record_stage_result(
        self,
        stage: StageName,
        result: object,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        self._ensure_running()
        if stage not in _STAGE_NAMES:
            raise ValueError(f"Unsupported execution stage: {stage}.")
        if not is_dataclass(result) or not _is_deeply_immutable(result):
            raise TypeError("Stage results must be deeply immutable dataclass instances.")
        plan_operation_id = getattr(result, "plan_operation_id", None)
        operation_id = getattr(result, "operation_id", None)
        if not isinstance(plan_operation_id, str) or not plan_operation_id:
            raise ValueError("Stage results must identify plan_operation_id.")
        self._require_operation(plan_operation_id)
        expected_operation_id = self._operation_ids[plan_operation_id]
        if operation_id != expected_operation_id:
            raise ValueError("Stage result operation_id does not match the plan.")
        when = timestamp or self._clock()
        _validate_timestamp(when, "timestamp")
        self._ensure_not_before_start(when)
        target = {
            "authorization": self._authorization_results,
            "precondition": self._precondition_results,
            "availability": self._availability_results,
        }[stage]
        existing_index = next(
            (index for index, item in enumerate(target)
             if item.plan_operation_id == plan_operation_id),
            None,
        )
        if existing_index is None:
            target.append(result)
            event_type = f"{stage}_result_recorded"
        else:
            target[existing_index] = result
            event_type = f"{stage}_result_updated"
        self._append_event(
            event_type,
            when,
            plan_operation_id=plan_operation_id,
            operation_id=expected_operation_id,
        )

    def update_operation_result(
        self,
        result: OperationResult,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        self._ensure_running()
        index = self._operation_index(result.plan_operation_id)
        previous = self._operation_results[index]
        if not self._valid_operation_transition(
            previous.execution_status, result.execution_status
        ):
            raise RuntimeError(
                "Invalid operation-result transition: "
                f"{previous.execution_status} -> {result.execution_status}."
            )
        when = timestamp or self._clock()
        _validate_timestamp(when, "timestamp")
        self._ensure_not_before_start(when)
        self._operation_results[index] = result
        self._append_event(
            "operation_result_updated",
            when,
            plan_operation_id=result.plan_operation_id,
            operation_id=self._operation_ids[result.plan_operation_id],
            data={"execution_status": result.execution_status},
        )

    def record_verification_result(
        self,
        result: VerificationResult,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        self._ensure_running()
        operation = self._require_operation(result.plan_operation_id)
        if operation.execution_status not in {"running", "succeeded", "failed", "indeterminate"}:
            raise RuntimeError("Verification requires an operation whose dispatch began.")
        if any(
            item.plan_operation_id == result.plan_operation_id
            for item in self._verification_results
        ):
            raise RuntimeError("A verification result already exists for this operation.")
        when = timestamp or self._clock()
        _validate_timestamp(when, "timestamp")
        self._ensure_not_before_start(when)
        self._verification_results.append(result)
        self._append_event(
            "verification_result_recorded",
            when,
            plan_operation_id=result.plan_operation_id,
            operation_id=self._operation_ids[result.plan_operation_id],
            data={"verification_status": result.status},
        )

    def record_follow_up_resolution(
        self,
        resolution: FollowUpResolution,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        """Retain one typed interruption finalization without fabricating a collaborator result."""
        self._ensure_running()
        if not isinstance(resolution, FollowUpResolution):
            raise TypeError("resolution must be a FollowUpResolution.")
        when = timestamp or resolution.finalized_at
        _validate_timestamp(when, "timestamp")
        has_follow_up_window = (
            self._follow_up_started_at is not None
            and self._follow_up_deadline is not None
        )
        if resolution.reason == "interrupted_without_follow_up":
            if has_follow_up_window:
                raise RuntimeError("No-window interruption resolution cannot use an active Follow-up window.")
        else:
            if not has_follow_up_window:
                raise RuntimeError("Deadline resolution requires an active Follow-up window.")
            if when < self._follow_up_deadline:
                raise ValueError("Follow-up resolution cannot be finalized before its deadline.")
        self._ensure_not_before_start(when)
        if resolution.finalized_at != when:
            raise ValueError("resolution.finalized_at must match the event timestamp.")
        self._require_operation(resolution.plan_operation_id)
        identity = (resolution.category, resolution.plan_operation_id, resolution.work_kind, resolution.admission_id)
        if any((item.category, item.plan_operation_id, item.work_kind, item.admission_id) == identity for item in self._follow_up_resolutions):
            raise RuntimeError("A follow-up resolution already exists for this obligation.")
        if resolution.category == "execution":
            operation = self._require_operation(resolution.plan_operation_id)
            if operation.execution_status != "running":
                raise RuntimeError("Execution finalization requires a running dispatched operation.")
            index = self._operation_index(resolution.plan_operation_id)
            self._operation_results[index] = OperationResult(
                plan_operation_id=operation.plan_operation_id,
                execution_status="indeterminate",
                data=operation.data, evidence=operation.evidence, error=operation.error,
            )
            self._append_event(
                "operation_result_updated", when,
                plan_operation_id=resolution.plan_operation_id,
                operation_id=self._operation_ids[resolution.plan_operation_id],
                data={"execution_status": "indeterminate"},
            )
        elif resolution.category == "verification":
            operation = self._require_operation(resolution.plan_operation_id)
            if operation.execution_status not in {"running", "succeeded", "failed", "indeterminate"}:
                raise RuntimeError("Verification finalization requires a dispatched operation.")
            if any(item.plan_operation_id == resolution.plan_operation_id for item in self._verification_results):
                raise RuntimeError("A verification result already exists for this operation.")
            self._verification_results.append(VerificationResult(
                plan_operation_id=resolution.plan_operation_id, status="not_verifiable",
                errors=(resolution.reason,),
            ))
            self._append_event(
                "verification_result_recorded", when,
                plan_operation_id=resolution.plan_operation_id,
                operation_id=self._operation_ids[resolution.plan_operation_id],
                data={"verification_status": "not_verifiable"},
            )
        else:
            stage_field = {
                "authorization_evaluation": "authorization_results",
                "condition_evaluation": "precondition_results",
                "availability_probe": "availability_results",
            }[resolution.work_kind]
            if any(getattr(item, "plan_operation_id", None) == resolution.plan_operation_id for item in getattr(self, f"_{stage_field}")):
                raise RuntimeError("A readiness result already exists for this operation.")
        self._follow_up_resolutions.append(resolution)
        self._append_event(
            "follow_up_item_finalized", when,
            plan_operation_id=resolution.plan_operation_id,
            operation_id=self._operation_ids[resolution.plan_operation_id],
            data={
                "category": resolution.category,
                "work_kind": resolution.work_kind,
                "status": resolution.status,
                "admission_id": resolution.admission_id or "",
                "work_id": resolution.work_id or "",
                "reason": resolution.reason,
            },
        )

    def finalize_follow_up(
        self,
        resolutions: tuple[FollowUpResolution, ...],
        status: ExecutionStatus,
        *,
        timestamp: datetime,
    ) -> None:
        """Apply all deadline resolutions and close the record in one draft."""
        self._ensure_running()
        if self._follow_up_started_at is None or self._follow_up_deadline is None:
            raise RuntimeError("Follow-up is not active.")
        _validate_timestamp(timestamp, "timestamp")
        if timestamp < self._follow_up_started_at:
            raise ValueError("Follow-up cannot close before it starts.")
        if timestamp < self._follow_up_deadline and resolutions:
            raise ValueError("Pending follow-up work cannot be finalized before the deadline.")
        for resolution in resolutions:
            self.record_follow_up_resolution(resolution, timestamp=timestamp)
        self.close(status, timestamp=timestamp)

    def finalize_interrupted(
        self,
        resolutions: tuple[FollowUpResolution, ...],
        status: ExecutionStatus,
        *,
        timestamp: datetime,
    ) -> None:
        """Resolve interruption obligations and close without a Follow-up window."""
        self._ensure_running()
        if self._follow_up_started_at is not None or self._follow_up_deadline is not None:
            raise RuntimeError("Interrupted finalization without Follow-up requires no active window.")
        _validate_timestamp(timestamp, "timestamp")
        self._ensure_not_before_start(timestamp)
        for resolution in resolutions:
            if resolution.reason != "interrupted_without_follow_up":
                raise ValueError("No-window resolutions require interrupted_without_follow_up reason.")
            self.record_follow_up_resolution(resolution, timestamp=timestamp)
        self.close(status, timestamp=timestamp)

    def set_follow_up_window(
        self,
        *,
        started_at: datetime,
        deadline: datetime,
    ) -> None:
        self._ensure_running()
        _validate_timestamp(started_at, "follow_up_started_at")
        _validate_timestamp(deadline, "follow_up_deadline")
        if deadline <= started_at:
            raise ValueError("follow-up deadline must be later than its start.")
        if self._started_at is not None and started_at < self._started_at:
            raise ValueError("follow-up cannot start before execution started.")
        self._ensure_not_before_creation(started_at)
        self._ensure_not_before_creation(deadline)
        if self._follow_up_started_at is not None:
            raise RuntimeError("The follow-up window has already been set.")
        self._follow_up_started_at = started_at
        self._follow_up_deadline = deadline
        self._append_event("follow_up_started", started_at, data={"deadline": deadline.isoformat()})

    def close(
        self,
        status: ExecutionStatus,
        *,
        timestamp: datetime | None = None,
    ) -> None:
        self._ensure_open()
        if status not in _TERMINAL_STATUSES:
            raise ValueError("close() requires a terminal execution status.")
        pending_exceptional_statuses = {"cancelled", "initialization_failed"}
        if self._status == "pending":
            if status not in pending_exceptional_statuses:
                raise RuntimeError(
                    "A pending record can only be closed as cancelled or initialization_failed."
                )
        elif self._status == "running":
            if status == "validation_failed":
                raise ValueError("validation_failed is only valid before execution starts.")
        else:
            raise RuntimeError("Only a pending or running record can be closed explicitly.")
        when = timestamp or self._clock()
        _validate_timestamp(when, "timestamp")
        if self._started_at is not None and when < self._started_at:
            raise ValueError("finished_at cannot precede started_at.")
        if status == "success" and not self._all_operations_verified():
            raise RuntimeError("Success requires every plan operation to be verified.")
        self._close(status, when)

    def view(self) -> ExecutionRecordView:
        """Return an immutable snapshot that cannot mutate this record."""
        return ExecutionRecordView(
            run_id=self._run_id,
            plan_id=self._plan_id,
            status=self._status,
            created_at=self._created_at,
            started_at=self._started_at,
            finished_at=self._finished_at,
            validation_result=self._validation_result,
            authorization_results=tuple(self._authorization_results),
            precondition_results=tuple(self._precondition_results),
            availability_results=tuple(self._availability_results),
            operation_results=tuple(self._operation_results),
            verification_results=tuple(self._verification_results),
            events=tuple(self._events),
            follow_up_started_at=self._follow_up_started_at,
            follow_up_deadline=self._follow_up_deadline,
        )

    def _append_event(
        self,
        event_type: str,
        timestamp: datetime,
        *,
        plan_operation_id: str | None = None,
        operation_id: str | None = None,
        implementation_id: str | None = None,
        data: Mapping[str, Any] | None = None,
    ) -> None:
        self._ensure_not_before_creation(timestamp)
        self._events.append(
            ExecutionEvent(
                sequence=len(self._events) + 1,
                timestamp=timestamp,
                event_type=event_type,
                plan_operation_id=plan_operation_id,
                operation_id=operation_id,
                implementation_id=implementation_id,
                data=data or {},
            )
        )

    def _close(self, status: ExecutionStatus, timestamp: datetime) -> None:
        self._status = status
        self._finished_at = timestamp
        self._append_event("execution_closed", timestamp, data={"status": status})

    def _ensure_open(self) -> None:
        if self.is_closed:
            raise RuntimeError("The execution record is closed and immutable.")

    def _ensure_running(self) -> None:
        self._ensure_open()
        if self._status != "running":
            raise RuntimeError("The execution record is not running.")

    def _ensure_not_before_creation(self, timestamp: datetime) -> None:
        if timestamp < self._created_at:
            raise ValueError("Lifecycle timestamps cannot precede created_at.")

    def _ensure_not_before_start(self, timestamp: datetime) -> None:
        self._ensure_not_before_creation(timestamp)
        if self._started_at is not None and timestamp < self._started_at:
            raise ValueError("Execution events cannot precede started_at.")

    @staticmethod
    def _plan_signature(plan: Plan) -> tuple[object, ...]:
        return tuple(
            (operation.id, operation.operation, _freeze(operation.parameters))
            for operation in plan.operations
        )

    def _operation_index(self, plan_operation_id: str) -> int:
        for index, result in enumerate(self._operation_results):
            if result.plan_operation_id == plan_operation_id:
                return index
        raise ValueError(f"Unknown plan_operation_id: {plan_operation_id}.")

    def _require_operation(self, plan_operation_id: str) -> OperationResult:
        return self._operation_results[self._operation_index(plan_operation_id)]

    @staticmethod
    def _valid_operation_transition(previous: str, current: str) -> bool:
        allowed = {
            "not_started": {"not_started", "running", "blocked"},
            "running": {"running", "succeeded", "failed", "indeterminate"},
            "succeeded": {"succeeded"},
            "failed": {"failed"},
            "blocked": {"blocked"},
            "indeterminate": {"indeterminate"},
        }
        return current in allowed[previous]

    def _all_operations_verified(self) -> bool:
        verified = {
            result.plan_operation_id
            for result in self._verification_results
            if result.status == "verified"
        }
        return bool(self._operation_results) and all(
            result.plan_operation_id in verified for result in self._operation_results
        )


class ExecutionRecord:
    """ExecutionRecord whose sole published state and history belong to EventStream."""

    _STAGE_FIELDS = {
        "authorization": "authorization_results",
        "precondition": "precondition_results",
        "availability": "availability_results",
    }

    def __init__(
        self,
        *,
        run_id: str,
        plan_id: str,
        event_stream: EventStream,
        emitter: EventEmitter,
        created_at: datetime | None = None,
        clock: Any = None,
    ) -> None:
        if not isinstance(event_stream, EventStream):
            raise TypeError("event_stream must be an EventStream.")
        if not isinstance(emitter, EventEmitter):
            raise TypeError("emitter must be an EventEmitter.")
        if event_stream.run_id != run_id:
            raise ValueError("EventStream run_id does not match execution record.")
        if emitter.source != "execution_record":
            raise ValueError("emitter source must be execution_record.")
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable.")
        if not isinstance(run_id, str) or not run_id:
            raise ValueError("run_id must be non-empty.")
        if not isinstance(plan_id, str) or not plan_id:
            raise ValueError("plan_id must be non-empty.")
        self._run_id = run_id
        self._plan_id = plan_id
        self._event_stream = event_stream
        self._emitter = emitter
        self._clock = clock or _utc_now
        timestamp = created_at if created_at is not None else self._clock()
        _validate_timestamp(timestamp, "created_at")
        initial = ExecutionRecordState(status="pending", created_at=timestamp)
        self._state_cell = event_stream.register_state_cell(
            owner="execution_record", emitter=emitter, initial_state=initial
        )
        specification = self._event_spec(
            "record_created", None, None, None, {}
        )
        result = event_stream.commit(
            PreparedTransition(
                state_cell=self._state_cell,
                expected_state=initial,
                new_state=initial,
                emitter=emitter,
                events=(specification,),
            )
        )
        if not result.committed:
            raise RuntimeError(
                f"Unable to publish initial execution record: {result.rejection_reason}."
            )

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def plan_id(self) -> str:
        return self._plan_id

    @property
    def event_stream(self) -> EventStream:
        return self._event_stream

    @property
    def state(self) -> ExecutionRecordState:
        return self._state_cell.read()

    def _snapshot_parts(self) -> tuple[ExecutionRecordState, tuple[Any, ...]]:
        snapshot = self._event_stream.snapshot()
        if snapshot.run_id != self._run_id:
            raise RuntimeError("ExecutionRecord snapshot belongs to another run.")
        state = snapshot.states.get("execution_record")
        if state is None or not isinstance(state, ExecutionRecordState):
            raise RuntimeError("ExecutionRecord StateCell is missing from EventStream snapshot.")
        return state, tuple(
            event for event in snapshot.events if event.source == "execution_record"
        )

    def _project_events(self, canonical_events: tuple[Any, ...]) -> tuple[ExecutionEvent, ...]:
        projected = []
        for event in canonical_events:
            data = event.data
            if not isinstance(data, Mapping) or set(data) != {"_record", "payload"}:
                raise RuntimeError("Malformed canonical ExecutionRecord event envelope.")
            metadata = data["_record"]
            payload = data["payload"]
            if not isinstance(metadata, Mapping) or set(metadata) != {
                "plan_operation_id", "operation_id", "implementation_id"
            }:
                raise RuntimeError("Malformed canonical ExecutionRecord event metadata.")
            if not isinstance(payload, Mapping):
                raise RuntimeError("Malformed canonical ExecutionRecord event payload.")
            projected.append(
                ExecutionEvent(
                    sequence=event.sequence,
                    timestamp=event.timestamp,
                    event_type=event.event_type,
                    plan_operation_id=metadata["plan_operation_id"],
                    operation_id=metadata["operation_id"],
                    implementation_id=metadata["implementation_id"],
                    data=payload,
                    _canonical_event=event,
                )
            )
        return tuple(projected)

    @staticmethod
    def _event_spec(
        event_type: str,
        plan_operation_id: str | None,
        operation_id: str | None,
        implementation_id: str | None,
        payload: Mapping[str, Any],
    ) -> EventSpecification:
        return EventSpecification(
            event_type=event_type,
            data={
                "_record": {
                    "plan_operation_id": plan_operation_id,
                    "operation_id": operation_id,
                    "implementation_id": implementation_id,
                },
                "payload": payload,
            },
        )

    def _draft(self, state: ExecutionRecordState) -> _ExecutionRecordDraft:
        draft = object.__new__(_ExecutionRecordDraft)
        draft._clock = self._clock
        draft._run_id = self._run_id
        draft._plan_id = self._plan_id
        draft._status = state.status
        draft._created_at = state.created_at
        draft._started_at = state.started_at
        draft._finished_at = state.finished_at
        draft._validation_result = state.validation_result
        draft._validated_plan = state.validated_plan
        draft._validated_plan_signature = state.validated_plan_signature
        draft._operation_ids = dict(state.operation_ids)
        draft._authorization_results = list(state.authorization_results)
        draft._precondition_results = list(state.precondition_results)
        draft._availability_results = list(state.availability_results)
        draft._operation_results = list(state.operation_results)
        draft._verification_results = list(state.verification_results)
        draft._follow_up_resolutions = list(state.follow_up_resolutions)
        draft._events = []
        draft._follow_up_started_at = state.follow_up_started_at
        draft._follow_up_deadline = state.follow_up_deadline
        return draft

    @staticmethod
    def _state_from_draft(draft: _ExecutionRecordDraft) -> ExecutionRecordState:
        validated_plan = draft._validated_plan
        return ExecutionRecordState(
            status=draft._status,
            created_at=draft._created_at,
            started_at=draft._started_at,
            finished_at=draft._finished_at,
            validation_result=draft._validation_result,
            validated_plan=validated_plan,
            validated_plan_signature=draft._validated_plan_signature,
            operation_ids=draft._operation_ids,
            authorization_results=tuple(draft._authorization_results),
            precondition_results=tuple(draft._precondition_results),
            availability_results=tuple(draft._availability_results),
            operation_results=tuple(draft._operation_results),
            verification_results=tuple(draft._verification_results),
            follow_up_resolutions=tuple(draft._follow_up_resolutions),
            follow_up_started_at=draft._follow_up_started_at,
            follow_up_deadline=draft._follow_up_deadline,
        )

    @staticmethod
    def _rejection_code(error: Exception) -> str:
        message = str(error).lower()
        if isinstance(error, TypeError):
            return "invalid_stage_result"
        if isinstance(error, ValueError):
            if "timestamp" in message or "precede" in message or "deadline" in message:
                return "invalid_timestamp" if "timestamp" in message else "invalid_follow_up_window"
            if "plan_id" in message:
                return "plan_id_mismatch"
            if "modified" in message:
                return "plan_content_modified"
            if "unknown plan_operation_id" in message:
                return "unknown_plan_operation"
            if "operation_id" in message:
                return "operation_id_mismatch"
            if "stage" in message:
                return "invalid_stage"
            if "event_type" in message:
                return "invalid_event_type"
            return "invalid_value"
        if isinstance(error, RuntimeError):
            if "closed" in message:
                return "record_closed"
            if "resolution" in message and "already" in message:
                return "follow_up_resolution_already_recorded"
            if "already" in message:
                if "validation" in message:
                    return "validation_already_recorded"
                if "verification" in message:
                    return "verification_already_recorded"
                if "follow-up" in message:
                    return "follow_up_already_set"
            if "success requires" in message:
                return "success_requires_verified_operations"
            if "transition" in message:
                return "invalid_operation_transition"
            if "running" in message or "pending" in message or "start" in message:
                return "invalid_lifecycle_state"
            if "verification requires" in message:
                return "verification_requires_dispatch"
            return "invalid_lifecycle_state"
        return "invalid_preparation"

    def _prepare(self, method_name: str, *args: Any, **kwargs: Any) -> PreparationResult:
        state = self.state
        draft = self._draft(state)
        try:
            getattr(draft, method_name)(*args, **kwargs)
            new_state = self._state_from_draft(draft)
            if new_state == state:
                new_state = state
            specifications = tuple(
                self._event_spec(
                    event.event_type,
                    event.plan_operation_id,
                    event.operation_id,
                    event.implementation_id,
                    event.data,
                )
                for event in draft._events
            )
            return PreparationResult(
                transition=PreparedTransition(
                    state_cell=self._state_cell,
                    expected_state=state,
                    new_state=new_state,
                    emitter=self._emitter,
                    events=specifications,
                )
            )
        except (TypeError, ValueError, RuntimeError) as error:
            return PreparationResult(rejection_reason=self._rejection_code(error))

    def _commit_preparation(self, preparation: PreparationResult) -> None:
        if preparation.transition is None:
            code = preparation.rejection_reason
            if code in {"invalid_stage_result"}:
                raise TypeError(f"ExecutionRecord preparation rejected: {code}.")
            if code in {
                "invalid_value", "invalid_timestamp", "invalid_follow_up_window",
                "plan_id_mismatch", "plan_content_modified",
                "unknown_plan_operation", "operation_id_mismatch", "invalid_stage",
                "invalid_event_type",
            }:
                raise ValueError(f"ExecutionRecord preparation rejected: {code}.")
            raise RuntimeError(f"ExecutionRecord preparation rejected: {code}.")
        result = self._event_stream.commit(preparation.transition)
        if not result.committed:
            raise RuntimeError(f"ExecutionRecord commit rejected: {result.rejection_reason}.")

    def prepare_record_validation_result(self, result: ValidationResult, *, timestamp: datetime | None = None) -> PreparationResult:
        return self._prepare("record_validation_result", result, timestamp=timestamp)

    def record_validation_result(self, result: ValidationResult, *, timestamp: datetime | None = None) -> None:
        preparation = self.prepare_record_validation_result(result, timestamp=timestamp)
        self._commit_preparation(preparation)

    def prepare_start(self, plan: Plan, *, timestamp: datetime | None = None) -> PreparationResult:
        return self._prepare("start", plan, timestamp=timestamp)

    def start(self, plan: Plan, *, timestamp: datetime | None = None) -> None:
        self._commit_preparation(self.prepare_start(plan, timestamp=timestamp))

    def prepare_record_stage_result(self, stage: StageName, result: object, *, timestamp: datetime | None = None) -> PreparationResult:
        return self._prepare("record_stage_result", stage, result, timestamp=timestamp)

    def record_stage_result(self, stage: StageName, result: object, *, timestamp: datetime | None = None) -> None:
        self._commit_preparation(self.prepare_record_stage_result(stage, result, timestamp=timestamp))

    def prepare_update_operation_result(self, result: OperationResult, *, timestamp: datetime | None = None) -> PreparationResult:
        return self._prepare("update_operation_result", result, timestamp=timestamp)

    def update_operation_result(self, result: OperationResult, *, timestamp: datetime | None = None) -> None:
        self._commit_preparation(self.prepare_update_operation_result(result, timestamp=timestamp))

    def prepare_record_verification_result(self, result: VerificationResult, *, timestamp: datetime | None = None) -> PreparationResult:
        return self._prepare("record_verification_result", result, timestamp=timestamp)

    def record_verification_result(self, result: VerificationResult, *, timestamp: datetime | None = None) -> None:
        self._commit_preparation(self.prepare_record_verification_result(result, timestamp=timestamp))

    def prepare_record_follow_up_resolution(self, resolution: FollowUpResolution, *, timestamp: datetime | None = None) -> PreparationResult:
        return self._prepare("record_follow_up_resolution", resolution, timestamp=timestamp)

    def record_follow_up_resolution(self, resolution: FollowUpResolution, *, timestamp: datetime | None = None) -> None:
        self._commit_preparation(self.prepare_record_follow_up_resolution(resolution, timestamp=timestamp))

    def prepare_finalize_follow_up(
        self, resolutions: tuple[FollowUpResolution, ...], status: ExecutionStatus,
        *, timestamp: datetime,
    ) -> PreparationResult:
        return self._prepare("finalize_follow_up", resolutions, status, timestamp=timestamp)

    def prepare_finalize_interrupted(
        self, resolutions: tuple[FollowUpResolution, ...], status: ExecutionStatus,
        *, timestamp: datetime,
    ) -> PreparationResult:
        return self._prepare("finalize_interrupted", resolutions, status, timestamp=timestamp)

    def prepare_set_follow_up_window(self, *, started_at: datetime, deadline: datetime) -> PreparationResult:
        return self._prepare("set_follow_up_window", started_at=started_at, deadline=deadline)

    def set_follow_up_window(self, *, started_at: datetime, deadline: datetime) -> None:
        self._commit_preparation(self.prepare_set_follow_up_window(started_at=started_at, deadline=deadline))

    def prepare_record_event(self, event_type: str, *, timestamp: datetime | None = None, plan_operation_id: str | None = None, operation_id: str | None = None, implementation_id: str | None = None, data: Mapping[str, Any] | None = None) -> PreparationResult:
        return self._prepare("record_event", event_type, timestamp=timestamp, plan_operation_id=plan_operation_id, operation_id=operation_id, implementation_id=implementation_id, data=data)

    def record_event(self, event_type: str, *, timestamp: datetime | None = None, plan_operation_id: str | None = None, operation_id: str | None = None, implementation_id: str | None = None, data: Mapping[str, Any] | None = None) -> None:
        self._commit_preparation(self.prepare_record_event(event_type, timestamp=timestamp, plan_operation_id=plan_operation_id, operation_id=operation_id, implementation_id=implementation_id, data=data))

    def prepare_close(self, status: ExecutionStatus, *, timestamp: datetime | None = None) -> PreparationResult:
        return self._prepare("close", status, timestamp=timestamp)

    def close(self, status: ExecutionStatus, *, timestamp: datetime | None = None) -> None:
        self._commit_preparation(self.prepare_close(status, timestamp=timestamp))

    def _current(self) -> ExecutionRecordState:
        return self._snapshot_parts()[0]

    @property
    def status(self) -> ExecutionStatus:
        return self._current().status

    @property
    def created_at(self) -> datetime:
        return self._current().created_at

    @property
    def started_at(self) -> datetime | None:
        return self._current().started_at

    @property
    def finished_at(self) -> datetime | None:
        return self._current().finished_at

    @property
    def validation_result(self) -> ValidationResultSnapshot | None:
        return self._current().validation_result

    @property
    def authorization_results(self) -> tuple[object, ...]:
        return self._current().authorization_results

    @property
    def precondition_results(self) -> tuple[object, ...]:
        return self._current().precondition_results

    @property
    def availability_results(self) -> tuple[object, ...]:
        return self._current().availability_results

    @property
    def operation_results(self) -> tuple[OperationResult, ...]:
        return self._current().operation_results

    @property
    def verification_results(self) -> tuple[VerificationResult, ...]:
        return self._current().verification_results

    @property
    def follow_up_resolutions(self) -> tuple[FollowUpResolution, ...]:
        return self._current().follow_up_resolutions

    @property
    def follow_up_started_at(self) -> datetime | None:
        return self._current().follow_up_started_at

    @property
    def follow_up_deadline(self) -> datetime | None:
        return self._current().follow_up_deadline

    @property
    def events(self) -> tuple[ExecutionEvent, ...]:
        return self._project_events(self._snapshot_parts()[1])

    @property
    def is_closed(self) -> bool:
        return self._current().finished_at is not None

    def view(self, stream_snapshot: EventStreamSnapshot | None = None) -> ExecutionRecordView:
        snapshot = stream_snapshot or self._event_stream.snapshot()
        if not isinstance(snapshot, EventStreamSnapshot):
            raise TypeError("stream_snapshot must be an EventStreamSnapshot.")
        if snapshot.run_id != self._run_id:
            raise ValueError("EventStream snapshot belongs to another execution run.")
        state = snapshot.states.get("execution_record")
        if not isinstance(state, ExecutionRecordState):
            raise RuntimeError("ExecutionRecord StateCell is missing from EventStream snapshot.")
        canonical = tuple(event for event in snapshot.events if event.source == "execution_record")
        return ExecutionRecordView(
            run_id=snapshot.run_id,
            plan_id=self._plan_id,
            status=state.status,
            created_at=state.created_at,
            started_at=state.started_at,
            finished_at=state.finished_at,
            validation_result=state.validation_result,
            authorization_results=state.authorization_results,
            precondition_results=state.precondition_results,
            availability_results=state.availability_results,
            operation_results=state.operation_results,
            verification_results=state.verification_results,
            follow_up_resolutions=state.follow_up_resolutions,
            events=self._project_events(canonical),
            follow_up_started_at=state.follow_up_started_at,
            follow_up_deadline=state.follow_up_deadline,
        )
