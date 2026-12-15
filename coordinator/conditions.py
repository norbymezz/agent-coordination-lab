"""Read-only, operation-scoped precondition evaluation contracts."""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, Protocol

from coordinator.catalog import ConditionDefinition
from coordinator.execution_control import ExecutionControlView
from coordinator.runtime_context import freeze_runtime_value
from coordinator.work_admission import (
    WorkAdmissionRejected,
    WorkAdmissionRunner,
    execute_child_work,
)

ConditionStatus = Literal["satisfied", "not_satisfied", "unknown"]
PreconditionStatus = Literal["satisfied", "not_satisfied", "unknown"]


class ControlViewProvider(Protocol):
    """Read-only access to the latest execution-control snapshot."""

    def view(self) -> ExecutionControlView: ...


@dataclass(frozen=True, slots=True)
class ConditionContextView:
    """Restricted immutable facts available to read-only condition checks."""

    environment: Mapping[str, object]
    resources: Mapping[str, object]
    application: Mapping[str, object]

    def __post_init__(self) -> None:
        for name in ("environment", "resources", "application"):
            value = freeze_runtime_value(getattr(self, name))
            if not isinstance(value, Mapping):
                raise TypeError(f"{name} must be a mapping.")
            object.__setattr__(self, name, value)


@dataclass(frozen=True, slots=True)
class ConditionEvaluationRequest:
    """Immutable request for exactly one declared condition."""

    plan_operation_id: str
    operation_id: str
    condition: ConditionDefinition
    resolved_parameters: Mapping[str, object]
    context: ConditionContextView
    control_view_provider: ControlViewProvider

    def __post_init__(self) -> None:
        for name in ("plan_operation_id", "operation_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string.")
        if not isinstance(self.condition, ConditionDefinition):
            raise TypeError("condition must be a ConditionDefinition.")
        if (
            not isinstance(self.condition.condition_id, str)
            or not self.condition.condition_id.strip()
        ):
            raise ValueError("condition.condition_id must be non-empty.")
        parameters = freeze_runtime_value(self.resolved_parameters)
        if not isinstance(parameters, Mapping):
            raise TypeError("resolved_parameters must be a mapping.")
        object.__setattr__(self, "resolved_parameters", parameters)
        if not isinstance(self.context, ConditionContextView):
            raise TypeError("context must be a ConditionContextView.")
        if not callable(getattr(self.control_view_provider, "view", None)):
            raise TypeError("control_view_provider must expose view().")


@dataclass(frozen=True, slots=True)
class ConditionCheckResult:
    """Sanitized output from one configured read-only condition checker."""

    status: ConditionStatus
    evidence: Mapping[str, object]
    reason_code: str | None = None

    def __post_init__(self) -> None:
        if self.status not in {"satisfied", "not_satisfied", "unknown"}:
            raise ValueError("Unsupported condition status.")
        evidence = freeze_runtime_value(self.evidence)
        if not isinstance(evidence, Mapping):
            raise TypeError("Condition evidence must be a mapping.")
        object.__setattr__(self, "evidence", evidence)
        _validate_reason_code(self.reason_code)


@dataclass(frozen=True, slots=True)
class ConditionEvaluation:
    plan_operation_id: str
    operation_id: str
    condition_id: str
    status: ConditionStatus
    evidence: Mapping[str, object]
    reason_code: str | None = None

    def __post_init__(self) -> None:
        for name in ("plan_operation_id", "operation_id", "condition_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string.")
        if self.status not in {"satisfied", "not_satisfied", "unknown"}:
            raise ValueError("Unsupported condition status.")
        evidence = freeze_runtime_value(self.evidence)
        if not isinstance(evidence, Mapping):
            raise TypeError("Condition evidence must be a mapping.")
        object.__setattr__(self, "evidence", evidence)
        _validate_reason_code(self.reason_code)


@dataclass(frozen=True, slots=True)
class PreconditionResult:
    plan_operation_id: str
    operation_id: str
    status: PreconditionStatus
    evaluations: tuple[ConditionEvaluation, ...]

    def __post_init__(self) -> None:
        if self.status not in {"satisfied", "not_satisfied", "unknown"}:
            raise ValueError("Unsupported precondition status.")
        evaluations = tuple(self.evaluations)
        if not all(isinstance(item, ConditionEvaluation) for item in evaluations):
            raise TypeError("evaluations must contain ConditionEvaluation values.")
        if any(
            item.plan_operation_id != self.plan_operation_id
            or item.operation_id != self.operation_id
            for item in evaluations
        ):
            raise ValueError("Condition evaluations must belong to the same operation.")
        statuses = [item.status for item in evaluations]
        expected_status: PreconditionStatus
        if "not_satisfied" in statuses:
            expected_status = "not_satisfied"
        elif "unknown" in statuses:
            expected_status = "unknown"
        else:
            expected_status = "satisfied"
        if self.status != expected_status:
            raise ValueError("Precondition status does not match its condition outcomes.")
        identifiers = [item.condition_id for item in evaluations]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Condition evaluation identifiers must be unique.")
        object.__setattr__(self, "evaluations", evaluations)


class ConditionChecker(Protocol):
    """One configured read-only observation for a stable condition identifier."""

    def evaluate(
        self, request: ConditionEvaluationRequest, timeout_seconds: float
    ) -> ConditionCheckResult: ...


def _validate_reason_code(value: str | None) -> None:
    if value is not None and (
        not isinstance(value, str) or not value or value.strip() != value
    ):
        raise ValueError("reason_code must be a non-empty trimmed string or None.")


def _control_block_reason(request: ConditionEvaluationRequest) -> str | None:
    try:
        view = request.control_view_provider.view()
    except Exception:
        return "control_view_unavailable"
    if not isinstance(view, ExecutionControlView):
        return "control_view_unavailable"
    if view.state == "interrupted" or view.scope != "plan_execution":
        return "interrupted_before_condition_evaluation"
    return None


class ConditionEvaluator:
    """Dispatch one condition to its configured read-only checker."""

    def __init__(self, checkers: Mapping[str, ConditionChecker]) -> None:
        if not isinstance(checkers, Mapping):
            raise TypeError("checkers must be a mapping.")
        copied: dict[str, ConditionChecker] = {}
        for condition_id, checker in checkers.items():
            if (
                not isinstance(condition_id, str)
                or not condition_id
                or condition_id.strip() != condition_id
            ):
                raise ValueError("Checker identifiers must be non-empty and trimmed.")
            if not callable(getattr(checker, "evaluate", None)):
                raise TypeError("Each condition checker must implement evaluate().")
            copied[condition_id] = checker
        self._checkers = MappingProxyType(copied)

    def evaluate(
        self, request: ConditionEvaluationRequest, timeout_seconds: float, *,
        work_runner: WorkAdmissionRunner | None = None,
    ) -> ConditionEvaluation:
        if not isinstance(request, ConditionEvaluationRequest):
            raise TypeError("request must be a ConditionEvaluationRequest.")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)):
            raise TypeError("timeout_seconds must be a positive number.")
        if not math.isfinite(float(timeout_seconds)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive.")

        condition_id = request.condition.condition_id
        control_reason = _control_block_reason(request)
        if control_reason is not None:
            return self._unknown(request, control_reason)
        checker = self._checkers.get(condition_id)
        if checker is None:
            return self._unknown(request, "condition_checker_not_configured")

        started = time.monotonic()
        try:
            result = execute_child_work(
                work_runner, "condition_evaluation",
                f"{request.plan_operation_id}:condition:{condition_id}",
                lambda: checker.evaluate(request, float(timeout_seconds)),
            )
            if not isinstance(result, ConditionCheckResult):
                return self._unknown(request, "malformed_condition_result")
            if time.monotonic() - started > timeout_seconds and result.status != "not_satisfied":
                return self._unknown(request, "condition_evaluation_timeout")
            return ConditionEvaluation(
                plan_operation_id=request.plan_operation_id,
                operation_id=request.operation_id,
                condition_id=condition_id,
                status=result.status,
                evidence=result.evidence,
                reason_code=result.reason_code,
            )
        except WorkAdmissionRejected as exc:
            return self._unknown(request, f"work_admission_{exc.reason}")
        except TimeoutError:
            return self._unknown(request, "condition_evaluation_timeout")
        except Exception:
            return self._unknown(request, "condition_evaluation_error")

    @staticmethod
    def _unknown(
        request: ConditionEvaluationRequest, reason_code: str
    ) -> ConditionEvaluation:
        return ConditionEvaluation(
            plan_operation_id=request.plan_operation_id,
            operation_id=request.operation_id,
            condition_id=request.condition.condition_id,
            status="unknown",
            evidence={},
            reason_code=reason_code,
        )


def aggregate_precondition_result(
    *,
    plan_operation_id: str,
    operation_id: str,
    conditions: tuple[ConditionDefinition, ...] | list[ConditionDefinition],
    evaluations: tuple[ConditionEvaluation, ...] | list[ConditionEvaluation],
    unstarted_reason: str = "interrupted_before_condition_evaluation",
) -> PreconditionResult:
    """Build an ordered aggregate, representing every unstarted condition explicitly."""
    condition_list = tuple(conditions)
    evaluation_list = tuple(evaluations)
    if not all(isinstance(item, ConditionDefinition) for item in condition_list):
        raise TypeError("conditions must contain ConditionDefinition values.")
    expected_ids = [condition.condition_id for condition in condition_list]
    if any(not isinstance(item, str) or not item.strip() for item in expected_ids):
        raise ValueError("Condition identifiers must be non-empty.")
    if len(expected_ids) != len(set(expected_ids)):
        raise ValueError("Condition identifiers must be unique within an operation.")
    received: dict[str, ConditionEvaluation] = {}
    for evaluation in evaluation_list:
        if not isinstance(evaluation, ConditionEvaluation):
            raise TypeError("evaluations must contain ConditionEvaluation values.")
        if (
            evaluation.plan_operation_id != plan_operation_id
            or evaluation.operation_id != operation_id
        ):
            raise ValueError("Condition evaluation belongs to another operation.")
        if evaluation.condition_id not in expected_ids:
            raise ValueError("Condition evaluation is not declared for this operation.")
        if evaluation.condition_id in received:
            raise ValueError("Duplicate condition evaluation.")
        received[evaluation.condition_id] = evaluation

    ordered: list[ConditionEvaluation] = []
    for condition in condition_list:
        result = received.get(condition.condition_id)
        if result is None:
            result = ConditionEvaluation(
                plan_operation_id=plan_operation_id,
                operation_id=operation_id,
                condition_id=condition.condition_id,
                status="unknown",
                evidence={},
                reason_code=unstarted_reason,
            )
        ordered.append(result)

    statuses = [result.status for result in ordered]
    if "not_satisfied" in statuses:
        aggregate: PreconditionStatus = "not_satisfied"
    elif "unknown" in statuses:
        aggregate = "unknown"
    else:
        aggregate = "satisfied"
    return PreconditionResult(
        plan_operation_id=plan_operation_id,
        operation_id=operation_id,
        status=aggregate,
        evaluations=tuple(ordered),
    )
