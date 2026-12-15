"""Independent, operation-scoped verification contracts and evaluator."""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from coordinator.catalog import EffectDefinition, VerificationDefinition
from coordinator.execution_control import ExecutionControlView
from coordinator.execution_record import OperationResult, VerificationResult
from coordinator.runtime_context import freeze_runtime_value
from coordinator.work_admission import WorkAdmissionRejected

ObservationStatus = Literal["satisfied", "not_satisfied", "unknown"]
_SAFE_CODE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_SAFE_REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./:-]{0,127}$")
_TERMINAL_EXECUTION_STATUSES = frozenset({"succeeded", "failed", "indeterminate"})


class ControlViewProvider(Protocol):
    """Read-only access to the latest execution-control snapshot."""

    def view(self) -> ExecutionControlView: ...


@dataclass(frozen=True, slots=True)
class VerificationEffectsView:
    """Deeply immutable snapshot of the effects declared for one operation."""

    state_changes: tuple[EffectDefinition, ...] = ()
    resource_changes: tuple[EffectDefinition, ...] = ()
    external_effects: tuple[EffectDefinition, ...] = ()

    def __post_init__(self) -> None:
        for name in ("state_changes", "resource_changes", "external_effects"):
            values = tuple(getattr(self, name))
            if not all(isinstance(item, EffectDefinition) for item in values):
                raise TypeError(f"{name} must contain EffectDefinition values.")
            object.__setattr__(self, name, values)


@dataclass(frozen=True, slots=True)
class VerificationContextView:
    """Restricted immutable observations and evidence sources for verification."""

    observations: Mapping[str, object]
    evidence_sources: Mapping[str, object]

    def __post_init__(self) -> None:
        for name in ("observations", "evidence_sources"):
            value = freeze_runtime_value(getattr(self, name))
            if not isinstance(value, Mapping):
                raise TypeError(f"{name} must be a mapping.")
            object.__setattr__(self, name, value)


@dataclass(frozen=True, slots=True)
class VerificationRequest:
    """Immutable request scoped to one already-dispatched operation occurrence."""

    plan_operation_id: str
    operation_id: str
    resolved_parameters: Mapping[str, object]
    verification: VerificationDefinition
    effects: VerificationEffectsView
    operation_result: OperationResult
    context: VerificationContextView
    control_view_provider: ControlViewProvider

    def __post_init__(self) -> None:
        for name in ("plan_operation_id", "operation_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string.")
        parameters = freeze_runtime_value(self.resolved_parameters)
        if not isinstance(parameters, Mapping):
            raise TypeError("resolved_parameters must be a mapping.")
        object.__setattr__(self, "resolved_parameters", parameters)
        if not isinstance(self.verification, VerificationDefinition):
            raise TypeError("verification must be a VerificationDefinition.")
        if not isinstance(self.effects, VerificationEffectsView):
            raise TypeError("effects must be a VerificationEffectsView.")
        if not isinstance(self.operation_result, OperationResult):
            raise TypeError("operation_result must be an OperationResult.")
        if self.operation_result.plan_operation_id != self.plan_operation_id:
            raise ValueError("operation_result must belong to plan_operation_id.")
        if self.operation_result.execution_status not in _TERMINAL_EXECUTION_STATUSES:
            raise ValueError("Verification requires a terminal dispatched operation result.")
        if not isinstance(self.context, VerificationContextView):
            raise TypeError("context must be a VerificationContextView.")
        if not callable(getattr(self.control_view_provider, "view", None)):
            raise TypeError("control_view_provider must expose view().")


@dataclass(frozen=True, slots=True)
class VerificationObservation:
    """One provider observation for one declared verification criterion."""

    criterion_id: str
    status: ObservationStatus
    evidence_refs: tuple[str, ...] = ()
    reason_code: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.criterion_id, str) or not _SAFE_CODE.fullmatch(self.criterion_id):
            raise ValueError("criterion_id must be a stable safe identifier.")
        if self.status not in {"satisfied", "not_satisfied", "unknown"}:
            raise ValueError("Unsupported verification observation status.")
        references = tuple(self.evidence_refs)
        if any(
            not isinstance(item, str) or not _SAFE_REFERENCE.fullmatch(item)
            for item in references
        ):
            raise ValueError("evidence_refs must contain safe evidence references.")
        object.__setattr__(self, "evidence_refs", references)
        _validate_reason_code(self.reason_code)
        if self.status in {"satisfied", "not_satisfied"} and not references:
            raise ValueError("Conclusive observations require evidence references.")
        if self.status == "unknown" and self.reason_code is None:
            raise ValueError("Unknown observations require a reason_code.")
        if self.status != "unknown" and self.reason_code is not None:
            raise ValueError("Only unknown observations may carry a reason_code.")


@dataclass(frozen=True, slots=True)
class VerificationEvidence:
    """Technical provider output; it deliberately contains no aggregate conclusion."""

    observations: tuple[VerificationObservation, ...]
    diagnostics: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        observations = tuple(self.observations)
        if not all(isinstance(item, VerificationObservation) for item in observations):
            raise TypeError("observations must contain VerificationObservation values.")
        identifiers = [item.criterion_id for item in observations]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Verification observation criterion identifiers must be unique.")
        diagnostics = tuple(self.diagnostics)
        for item in diagnostics:
            _validate_reason_code(item)
        object.__setattr__(self, "observations", observations)
        object.__setattr__(self, "diagnostics", diagnostics)


class VerificationWorkRunner(Protocol):
    """Narrow runner protocol shared by normal and Follow-up verification."""

    def run(
        self, work_kind: Literal["verification"], work_id: str,
        callback: Callable[[], VerificationEvidence],
    ) -> VerificationEvidence: ...


class VerificationProvider(Protocol):
    """Read-only source of technical observations; it cannot decide verification status."""

    def verify(
        self, request: VerificationRequest, timeout_seconds: float
    ) -> VerificationEvidence: ...


def _validate_reason_code(value: str | None) -> None:
    if value is not None and (
        not isinstance(value, str) or not _SAFE_CODE.fullmatch(value)
    ):
        raise ValueError("reason_code must be a safe stable identifier or None.")


def _not_verifiable(plan_operation_id: str, *errors: str) -> VerificationResult:
    return VerificationResult(
        plan_operation_id=plan_operation_id,
        status="not_verifiable",
        evidence=(),
        errors=tuple(errors) or ("verification_evidence_insufficient",),
    )


def _control_budget(request: VerificationRequest) -> tuple[ExecutionControlView | None, str | None]:
    try:
        view = request.control_view_provider.view()
    except Exception:
        return None, "verification_control_view_unavailable"
    if not isinstance(view, ExecutionControlView):
        return None, "verification_control_view_unavailable"
    if view.state == "closed" or view.scope == "closed":
        return None, "verification_scope_closed"
    if view.scope == "plan_execution":
        if view.state not in {"active", "cancellation_pending"}:
            return None, "verification_scope_not_permitted"
    elif view.scope == "post_interruption_follow_up":
        if view.state != "interrupted":
            return None, "verification_scope_not_permitted"
    else:
        return None, "verification_scope_not_permitted"
    return view, None


class VerificationEvaluator:
    """Translate provider observations into the single terminal verification result."""

    def __init__(self, provider: VerificationProvider) -> None:
        if not callable(getattr(provider, "verify", None)):
            raise TypeError("provider must implement verify().")
        self._provider = provider

    def evaluate(
        self, request: VerificationRequest, timeout_seconds: float, *,
        work_runner: VerificationWorkRunner | None = None,
    ) -> VerificationResult:
        if not isinstance(request, VerificationRequest):
            raise TypeError("request must be a VerificationRequest.")
        if (
            isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
        ):
            raise ValueError("timeout_seconds must be a positive finite number.")

        plan_operation_id = request.plan_operation_id
        criteria = tuple(request.verification.criteria)
        if not criteria:
            return _not_verifiable(plan_operation_id, "verification_criteria_missing")
        criterion_ids = tuple(item.criterion_id for item in criteria)
        if (
            len(criterion_ids) != len(set(criterion_ids))
            or any(not isinstance(item, str) or not _SAFE_CODE.fullmatch(item) for item in criterion_ids)
        ):
            return _not_verifiable(plan_operation_id, "verification_criteria_invalid")

        view, control_error = _control_budget(request)
        if control_error is not None or view is None:
            return _not_verifiable(plan_operation_id, control_error or "verification_scope_not_permitted")

        budget = float(timeout_seconds)
        if view.remaining_time_seconds is not None:
            if (
                isinstance(view.remaining_time_seconds, bool)
                or not isinstance(view.remaining_time_seconds, (int, float))
                or not math.isfinite(view.remaining_time_seconds)
            ):
                return _not_verifiable(plan_operation_id, "verification_time_budget_invalid")
            budget = min(budget, float(view.remaining_time_seconds))
        if budget <= 0:
            return _not_verifiable(plan_operation_id, "verification_budget_exhausted")

        if work_runner is not None and not callable(getattr(work_runner, "run", None)):
            return _not_verifiable(plan_operation_id, "verification_work_runner_invalid")

        deadline = time.monotonic() + budget
        try:
            callback = lambda: self._provider.verify(request, budget)
            if work_runner is None:
                evidence = callback()
            else:
                evidence = work_runner.run(
                    "verification",
                    f"{plan_operation_id}:verification:{request.operation_id}",
                    callback,
                )
        except WorkAdmissionRejected as exc:
            return _not_verifiable(plan_operation_id, f"work_admission_{exc.reason}")
        except TimeoutError:
            return _not_verifiable(plan_operation_id, "verification_provider_timeout")
        except Exception:
            return _not_verifiable(plan_operation_id, "verification_provider_error")

        if time.monotonic() >= deadline:
            return _not_verifiable(plan_operation_id, "verification_provider_timeout")
        if not isinstance(evidence, VerificationEvidence):
            return _not_verifiable(plan_operation_id, "verification_evidence_invalid")

        observations = {item.criterion_id: item for item in evidence.observations}
        expected = set(criterion_ids)
        actual = set(observations)
        if actual - expected:
            return _not_verifiable(plan_operation_id, "verification_evidence_unexpected_criterion")

        missing = expected - actual
        ordered = [observations[item] for item in criterion_ids if item in observations]
        result_evidence = tuple(
            f"{item.criterion_id}:{item.status}:{reference}"
            for item in ordered
            for reference in item.evidence_refs
        )
        diagnostics = tuple(evidence.diagnostics)
        if any(item.status == "not_satisfied" for item in ordered):
            return VerificationResult(
                plan_operation_id=plan_operation_id,
                status="failed",
                evidence=result_evidence,
                errors=diagnostics,
            )
        if missing:
            errors = ("verification_evidence_incomplete", *tuple(
                f"verification_missing_{item}" for item in criterion_ids if item in missing
            ))
            return VerificationResult(
                plan_operation_id=plan_operation_id,
                status="not_verifiable",
                evidence=result_evidence,
                errors=errors,
            )
        if all(item.status == "satisfied" for item in ordered):
            return VerificationResult(
                plan_operation_id=plan_operation_id,
                status="verified",
                evidence=result_evidence,
                errors=diagnostics,
            )
        unknown_errors = tuple(
            f"verification_{item.criterion_id}_{item.reason_code}"
            for item in ordered
            if item.status == "unknown"
        )
        return VerificationResult(
            plan_operation_id=plan_operation_id,
            status="not_verifiable",
            evidence=result_evidence,
            errors=(*diagnostics, *unknown_errors),
        )
