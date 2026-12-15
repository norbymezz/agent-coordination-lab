"""Deterministic, read-only assessment of implementation availability."""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Literal

from coordinator.catalog import OperationDefinition
from coordinator.implementations.registry import (
    ConfigurationValidationError,
    Registry,
    normalize_configuration,
)
from coordinator.runtime_context import (
    RuntimeContext,
    RuntimeContextView,
    build_runtime_context_view,
)
from coordinator.sanitization import sanitize_text, sensitive_configuration_values
from coordinator.work_admission import (
    WorkAdmissionRejected,
    WorkAdmissionRunner,
    execute_child_work,
)


AvailabilityStatus = Literal["available", "unavailable", "unknown"]


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """Immutable outcome returned by one implementation availability probe."""

    status: AvailabilityStatus
    evidence: tuple[str, ...] = ()
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.status not in ("available", "unavailable", "unknown"):
            raise ValueError("ProbeResult status is invalid.")
        if isinstance(self.evidence, str) or not isinstance(self.evidence, (tuple, list)):
            raise TypeError("ProbeResult evidence must be a sequence of strings.")
        if any(not isinstance(item, str) for item in self.evidence):
            raise TypeError("ProbeResult evidence entries must be strings.")
        if self.reason is not None and not isinstance(self.reason, str):
            raise TypeError("ProbeResult reason must be a string or None.")
        object.__setattr__(self, "evidence", tuple(self.evidence))


@dataclass(frozen=True, slots=True)
class CandidateAvailability:
    """Availability conclusion for one declared implementation candidate."""

    implementation_id: str
    status: AvailabilityStatus
    evidence: tuple[str, ...] = ()
    reason: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.implementation_id, str) or not self.implementation_id.strip():
            raise ValueError("implementation_id must be a non-empty string.")
        if self.status not in ("available", "unavailable", "unknown"):
            raise ValueError("Candidate availability status is invalid.")
        if isinstance(self.evidence, str) or not isinstance(self.evidence, (tuple, list)):
            raise TypeError("Candidate evidence must be a sequence of strings.")
        if any(not isinstance(item, str) for item in self.evidence):
            raise TypeError("Candidate evidence entries must be strings.")
        if self.reason is not None and not isinstance(self.reason, str):
            raise TypeError("Candidate reason must be a string or None.")
        object.__setattr__(self, "evidence", tuple(self.evidence))


@dataclass(frozen=True, slots=True)
class AvailabilityResult:
    """Complete operation-occurrence availability assessment."""

    plan_operation_id: str
    operation_id: str
    status: AvailabilityStatus
    candidates: tuple[CandidateAvailability, ...]
    reason: str | None = None

    def __post_init__(self) -> None:
        for name, value in (
            ("plan_operation_id", self.plan_operation_id),
            ("operation_id", self.operation_id),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string.")
        if self.status not in ("available", "unavailable", "unknown"):
            raise ValueError("AvailabilityResult status is invalid.")
        if isinstance(self.candidates, (str, bytes)):
            raise TypeError("candidates must be a sequence of CandidateAvailability values.")
        candidates = tuple(self.candidates)
        if any(not isinstance(item, CandidateAvailability) for item in candidates):
            raise TypeError("candidates must contain CandidateAvailability values.")
        identifiers = [item.implementation_id for item in candidates]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Candidate implementation identifiers must be unique.")
        if identifiers != sorted(identifiers):
            raise ValueError("Candidate assessments must be sorted by implementation_id.")
        if self.status != _aggregate(candidates):
            raise ValueError("AvailabilityResult status does not match candidate assessments.")
        if self.reason is not None and not isinstance(self.reason, str):
            raise TypeError("reason must be a string or None.")
        object.__setattr__(self, "candidates", candidates)


def _aggregate(candidates: tuple[CandidateAvailability, ...]) -> AvailabilityStatus:
    if any(item.status == "available" for item in candidates):
        return "available"
    if candidates and all(item.status == "unavailable" for item in candidates):
        return "unavailable"
    return "unknown" if candidates else "unavailable"


def _validate_timeout(timeout_seconds: float) -> float:
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise ValueError("timeout_seconds must be a positive finite number.")
    return float(timeout_seconds)


class Availability:
    """Assess every catalog candidate without selecting or invoking one."""

    def assess(
        self,
        operation: OperationDefinition,
        plan_operation_id: str,
        runtime_context: RuntimeContext,
        registry: Registry,
        timeout_seconds: float,
        *,
        work_runner: WorkAdmissionRunner | None = None,
    ) -> AvailabilityResult:
        if not isinstance(operation, OperationDefinition):
            raise TypeError("operation must be an OperationDefinition.")
        if not isinstance(plan_operation_id, str) or not plan_operation_id.strip():
            raise ValueError("plan_operation_id must be a non-empty string.")
        if not isinstance(runtime_context, RuntimeContext):
            raise TypeError("runtime_context must be a RuntimeContext.")
        if not isinstance(registry, Registry):
            raise TypeError("registry must be a Registry.")
        budget = _validate_timeout(timeout_seconds)
        deadline = time.monotonic() + budget
        declared = sorted(reference.implementation_id for reference in operation.implementations)
        if len(declared) != len(set(declared)):
            raise ValueError("Operation implementation identifiers must be unique.")

        assessments: list[CandidateAvailability] = []
        for implementation_id in declared:
            definition = registry.get(implementation_id)
            if definition is None:
                assessments.append(CandidateAvailability(
                    implementation_id, "unavailable", reason="implementation_not_registered"
                ))
                continue

            try:
                raw_configuration = runtime_context.implementation_config.get(
                    implementation_id, {}
                )
                normalized = normalize_configuration(
                    definition.configuration, raw_configuration
                )
            except ConfigurationValidationError as exc:
                assessments.append(CandidateAvailability(
                    implementation_id, "unknown", reason=exc.code
                ))
                continue
            except (TypeError, ValueError):
                assessments.append(CandidateAvailability(
                    implementation_id, "unknown", reason="implementation_config_invalid"
                ))
                continue

            sensitive = sensitive_configuration_values(normalized, definition.configuration)
            if definition.availability_probe is None:
                assessments.append(CandidateAvailability(
                    implementation_id, "unknown",
                    reason="availability_probe_not_declared",
                ))
                continue

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                assessments.append(CandidateAvailability(
                    implementation_id, "unknown", reason="availability_timeout"
                ))
                continue

            view = build_runtime_context_view(
                runtime_context, implementation_id, normalized
            )
            try:
                probe_result = execute_child_work(
                    work_runner, "availability_probe",
                    f"{plan_operation_id}:availability:{implementation_id}",
                    lambda: definition.availability_probe(view, remaining),
                )
                if not isinstance(probe_result, ProbeResult):
                    raise TypeError("Probe returned an invalid result type.")
                evidence = tuple(
                    sanitize_text(item, sensitive) for item in probe_result.evidence
                )
                reason = (
                    sanitize_text(probe_result.reason, sensitive)
                    if probe_result.reason is not None else None
                )
                assessments.append(CandidateAvailability(
                    implementation_id, probe_result.status, evidence, reason
                ))
            except WorkAdmissionRejected as exc:
                assessments.append(CandidateAvailability(
                    implementation_id, "unknown",
                    reason=f"work_admission_{exc.reason}",
                ))
            except TimeoutError:
                assessments.append(CandidateAvailability(
                    implementation_id, "unknown", reason="availability_probe_timeout"
                ))
            except Exception as exc:
                assessments.append(CandidateAvailability(
                    implementation_id, "unknown",
                    reason=f"availability_probe_error:{type(exc).__name__}",
                ))

        candidates = tuple(assessments)
        status = _aggregate(candidates)
        reason = "no_implementations_declared" if not candidates else None
        return AvailabilityResult(
            plan_operation_id=plan_operation_id,
            operation_id=operation.operation_id,
            status=status,
            candidates=candidates,
            reason=reason,
        )


def assess_availability(
    operation: OperationDefinition,
    plan_operation_id: str,
    runtime_context: RuntimeContext,
    registry: Registry,
    timeout_seconds: float,
    *,
    work_runner: WorkAdmissionRunner | None = None,
) -> AvailabilityResult:
    """Functional façade for Availability.assess."""
    return Availability().assess(
        operation, plan_operation_id, runtime_context, registry, timeout_seconds,
        work_runner=work_runner,
    )
