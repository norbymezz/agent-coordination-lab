"""Deterministic selection and invocation of an available implementation."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Literal, Mapping

from coordinator.availability import AvailabilityResult
from coordinator.catalog import OperationDefinition
from coordinator.implementations.registry import (
    ConfigurationValidationError,
    Registry,
    normalize_configuration,
)
from coordinator.invocation import InvocationRequest, InvocationResponse
from coordinator.runtime_context import RuntimeContext
from coordinator.sanitization import (
    sanitize_value,
    sensitive_configuration_values,
)
from coordinator.work_admission import (
    WorkAdmissionRejected,
    WorkAdmissionRunner,
    execute_child_work,
)


DispatchStatus = Literal["succeeded", "failed", "indeterminate"]


@dataclass(frozen=True, slots=True)
class DispatchResult:
    """Immutable result of selecting and invoking one implementation."""

    plan_operation_id: str
    operation_id: str
    status: DispatchStatus
    implementation_id: str | None = None
    response: InvocationResponse | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        for name, value in (
            ("plan_operation_id", self.plan_operation_id),
            ("operation_id", self.operation_id),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string.")
        if self.status not in ("succeeded", "failed", "indeterminate"):
            raise ValueError("DispatchResult status is invalid.")
        if self.implementation_id is not None and (
            not isinstance(self.implementation_id, str) or not self.implementation_id.strip()
        ):
            raise ValueError("implementation_id must be a non-empty string or None.")
        if self.response is not None and not isinstance(self.response, InvocationResponse):
            raise TypeError("response must be an InvocationResponse or None.")
        if self.response is None:
            if self.status != "failed":
                raise ValueError("A dispatch without an invocation response must be failed.")
        elif self.status != self.response.status:
            raise ValueError("DispatchResult status must match InvocationResponse status.")
        if self.reason is not None and not isinstance(self.reason, str):
            raise TypeError("reason must be a string or None.")


def _validate_timeout(timeout_seconds: float) -> float:
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise ValueError("timeout_seconds must be a positive finite number.")
    return float(timeout_seconds)


class Dispatcher:
    """Select the highest-priority available candidate and invoke it once."""

    def dispatch(
        self,
        operation: OperationDefinition,
        plan_operation_id: str,
        availability: AvailabilityResult,
        parameters: Mapping[str, Any],
        runtime_context: RuntimeContext,
        registry: Registry,
        timeout_seconds: float,
        *,
        work_runner: WorkAdmissionRunner | None = None,
        on_invocation_started: Callable[[], None] | None = None,
    ) -> DispatchResult:
        if not isinstance(operation, OperationDefinition):
            raise TypeError("operation must be an OperationDefinition.")
        if not isinstance(availability, AvailabilityResult):
            raise TypeError("availability must be an AvailabilityResult.")
        if availability.plan_operation_id != plan_operation_id:
            raise ValueError("Availability result belongs to another plan operation.")
        if availability.operation_id != operation.operation_id:
            raise ValueError("Availability result belongs to another operation.")
        if not isinstance(runtime_context, RuntimeContext):
            raise TypeError("runtime_context must be a RuntimeContext.")
        if not isinstance(registry, Registry):
            raise TypeError("registry must be a Registry.")
        if not isinstance(parameters, Mapping):
            raise TypeError("parameters must be a mapping.")
        budget = _validate_timeout(timeout_seconds)
        if on_invocation_started is not None and not callable(on_invocation_started):
            raise TypeError("on_invocation_started must be callable or None.")

        declared = sorted(reference.implementation_id for reference in operation.implementations)
        assessed = [item.implementation_id for item in availability.candidates]
        if declared != assessed:
            raise ValueError("Availability result does not assess the operation's exact candidates.")

        if availability.status != "available":
            return DispatchResult(
                plan_operation_id, operation.operation_id, "failed",
                reason=f"availability_{availability.status}",
            )

        candidates = [
            registry.get(item.implementation_id)
            for item in availability.candidates
            if item.status == "available"
        ]
        if any(definition is None for definition in candidates):
            raise ValueError("Availability references an implementation absent from the Registry.")
        selected = min(
            (definition for definition in candidates if definition is not None),
            key=lambda definition: (-definition.priority, definition.implementation_id),
        )

        try:
            raw_configuration = runtime_context.implementation_config.get(
                selected.implementation_id, {}
            )
            normalized = normalize_configuration(
                selected.configuration, raw_configuration
            )
        except ConfigurationValidationError as exc:
            return DispatchResult(
                plan_operation_id, operation.operation_id, "failed",
                implementation_id=selected.implementation_id,
                reason=exc.code,
            )
        except (TypeError, ValueError):
            return DispatchResult(
                plan_operation_id, operation.operation_id, "failed",
                implementation_id=selected.implementation_id,
                reason="implementation_config_invalid",
            )

        sensitive = sensitive_configuration_values(normalized, selected.configuration)
        request = InvocationRequest(
            operation_id=operation.operation_id,
            plan_operation_id=plan_operation_id,
            parameters=parameters,
            implementation_config=normalized,
        )
        try:
            def invoke_selected():
                if on_invocation_started is not None:
                    on_invocation_started()
                return selected.invoker(request, budget)

            response = execute_child_work(
                work_runner, "invocation",
                f"{plan_operation_id}:invocation:{operation.operation_id}",
                invoke_selected,
            )
            if not isinstance(response, InvocationResponse):
                raise TypeError("Invoker returned an invalid response type.")
            response = InvocationResponse(
                status=response.status,
                data=sanitize_value(response.data, sensitive),
                evidence=sanitize_value(response.evidence, sensitive),
                error=(
                    sanitize_value(response.error, sensitive)
                    if response.error is not None else None
                ),
            )
        except WorkAdmissionRejected as exc:
            return DispatchResult(
                plan_operation_id, operation.operation_id, "failed",
                implementation_id=selected.implementation_id,
                reason=f"work_admission_{exc.reason}",
            )
        except Exception as exc:
            code = "invocation_timeout" if isinstance(exc, TimeoutError) else "invocation_error"
            response = InvocationResponse(
                status="indeterminate",
                error={"code": code, "exception_type": type(exc).__name__},
            )

        return DispatchResult(
            plan_operation_id=plan_operation_id,
            operation_id=operation.operation_id,
            status=response.status,
            implementation_id=selected.implementation_id,
            response=response,
        )


def dispatch_operation(
    operation: OperationDefinition,
    plan_operation_id: str,
    availability: AvailabilityResult,
    parameters: Mapping[str, Any],
    runtime_context: RuntimeContext,
    registry: Registry,
    timeout_seconds: float,
    *,
    work_runner: WorkAdmissionRunner | None = None,
    on_invocation_started: Callable[[], None] | None = None,
) -> DispatchResult:
    """Functional façade for Dispatcher.dispatch."""
    return Dispatcher().dispatch(
        operation, plan_operation_id, availability, parameters,
        runtime_context, registry, timeout_seconds,
        work_runner=work_runner,
        on_invocation_started=on_invocation_started,
    )
