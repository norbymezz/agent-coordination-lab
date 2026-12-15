"""Operation-scoped authorization evaluation contracts and evaluator."""

from __future__ import annotations

import math
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from coordinator.catalog import (
    AuthorizationRequirement,
    EffectDefinition,
    Effects,
)
from coordinator.execution_control import ExecutionControlView
from coordinator.runtime_context import freeze_runtime_value
from coordinator.work_admission import (
    WorkAdmissionRejected,
    WorkAdmissionRunner,
    execute_child_work,
)

PolicyStatus = Literal["permitted", "prohibited", "unknown"]
ConsentStatus = Literal[
    "not_required", "not_requested", "approved", "denied", "unknown"
]
AuthorizationStatus = Literal["authorized", "denied", "unknown"]
ConsentDecisionStatus = Literal["approved", "denied", "unknown"]


class ControlViewProvider(Protocol):
    """Read-only access to the latest execution-control snapshot."""

    def view(self) -> ExecutionControlView: ...


@dataclass(frozen=True, slots=True)
class AuthorizationContextView:
    """Restricted immutable facts relevant to one authorization decision."""

    actor: Mapping[str, object]
    resources: Mapping[str, object]
    application: Mapping[str, object]
    environment: Mapping[str, object]

    def __post_init__(self) -> None:
        for name in ("actor", "resources", "application", "environment"):
            value = freeze_runtime_value(getattr(self, name))
            if not isinstance(value, Mapping):
                raise TypeError(f"{name} must be a mapping.")
            object.__setattr__(self, name, value)


@dataclass(frozen=True, slots=True)
class AuthorizationEffectsView:
    """Deeply immutable snapshot of the operation's declared effects."""

    state_changes: tuple[EffectDefinition, ...] = ()
    resource_changes: tuple[EffectDefinition, ...] = ()
    external_effects: tuple[EffectDefinition, ...] = ()

    def __post_init__(self) -> None:
        for name in ("state_changes", "resource_changes", "external_effects"):
            values = tuple(getattr(self, name))
            if not all(isinstance(item, EffectDefinition) for item in values):
                raise TypeError(f"{name} must contain EffectDefinition values.")
            object.__setattr__(self, name, values)

    @classmethod
    def from_catalog(cls, effects: Effects) -> AuthorizationEffectsView:
        if not isinstance(effects, Effects):
            raise TypeError("effects must be an Effects instance.")
        return cls(
            state_changes=tuple(effects.state_changes),
            resource_changes=tuple(effects.resource_changes),
            external_effects=tuple(effects.external_effects),
        )


@dataclass(frozen=True, slots=True)
class AuthorizationRequest:
    """Immutable request scoped to one PlanOperation occurrence."""

    plan_operation_id: str
    operation_id: str
    resolved_parameters: Mapping[str, object]
    requirements: tuple[AuthorizationRequirement, ...]
    effects: AuthorizationEffectsView
    context: AuthorizationContextView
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
        requirements = tuple(self.requirements)
        if not all(isinstance(item, AuthorizationRequirement) for item in requirements):
            raise TypeError("requirements must contain AuthorizationRequirement values.")
        identifiers = [item.requirement_id for item in requirements]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Authorization requirement identifiers must be unique.")
        object.__setattr__(self, "requirements", requirements)
        if not isinstance(self.effects, AuthorizationEffectsView):
            raise TypeError("effects must be an AuthorizationEffectsView.")
        if not isinstance(self.context, AuthorizationContextView):
            raise TypeError("context must be an AuthorizationContextView.")
        if not callable(getattr(self.control_view_provider, "view", None)):
            raise TypeError("control_view_provider must expose view().")


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    """Sanitized result from one policy check."""

    status: PolicyStatus
    evidence: Mapping[str, object]
    reason_code: str | None = None

    def __post_init__(self) -> None:
        if self.status not in {"permitted", "prohibited", "unknown"}:
            raise ValueError("Unsupported policy status.")
        evidence = freeze_runtime_value(self.evidence)
        if not isinstance(evidence, Mapping):
            raise TypeError("Policy evidence must be a mapping.")
        object.__setattr__(self, "evidence", evidence)
        _validate_reason_code(self.reason_code)


@dataclass(frozen=True, slots=True)
class ConsentDecision:
    """Sanitized result from one explicit consent interaction."""

    status: ConsentDecisionStatus
    reason_code: str | None = None

    def __post_init__(self) -> None:
        if self.status not in {"approved", "denied", "unknown"}:
            raise ValueError("Unsupported consent decision status.")
        _validate_reason_code(self.reason_code)


@dataclass(frozen=True, slots=True)
class AuthorizationRequirementResult:
    requirement_id: str
    policy_status: PolicyStatus
    consent_status: ConsentStatus
    evidence: Mapping[str, object]
    reason_code: str | None = None

    def __post_init__(self) -> None:
        if not self.requirement_id:
            raise ValueError("requirement_id must be non-empty.")
        if self.policy_status not in {"permitted", "prohibited", "unknown"}:
            raise ValueError("Unsupported requirement policy status.")
        if self.consent_status not in {
            "not_required", "not_requested", "approved", "denied", "unknown"
        }:
            raise ValueError("Unsupported requirement consent status.")
        evidence = freeze_runtime_value(self.evidence)
        if not isinstance(evidence, Mapping):
            raise TypeError("Requirement evidence must be a mapping.")
        object.__setattr__(self, "evidence", evidence)
        _validate_reason_code(self.reason_code)


@dataclass(frozen=True, slots=True)
class AuthorizationResult:
    plan_operation_id: str
    operation_id: str
    status: AuthorizationStatus
    policy_status: PolicyStatus
    policy_evidence: Mapping[str, object]
    consent_status: ConsentStatus
    requirements: tuple[AuthorizationRequirementResult, ...]
    reason_code: str | None = None

    def __post_init__(self) -> None:
        for name in ("plan_operation_id", "operation_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string.")
        if self.status not in {"authorized", "denied", "unknown"}:
            raise ValueError("Unsupported authorization status.")
        if self.policy_status not in {"permitted", "prohibited", "unknown"}:
            raise ValueError("Unsupported operation policy status.")
        if self.consent_status not in {
            "not_required", "not_requested", "approved", "denied", "unknown"
        }:
            raise ValueError("Unsupported aggregate consent status.")
        evidence = freeze_runtime_value(self.policy_evidence)
        if not isinstance(evidence, Mapping):
            raise TypeError("policy_evidence must be a mapping.")
        object.__setattr__(self, "policy_evidence", evidence)
        requirements = tuple(self.requirements)
        if not all(
            isinstance(item, AuthorizationRequirementResult) for item in requirements
        ):
            raise TypeError("requirements must contain AuthorizationRequirementResult values.")
        identifiers = [item.requirement_id for item in requirements]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Authorization result requirement identifiers must be unique.")
        object.__setattr__(self, "requirements", requirements)
        policy_statuses = [self.policy_status] + [
            item.policy_status for item in requirements
        ]
        consent_statuses = [item.consent_status for item in requirements]
        if "prohibited" in policy_statuses or "denied" in consent_statuses:
            expected_status: AuthorizationStatus = "denied"
        elif "unknown" in policy_statuses or "unknown" in consent_statuses:
            expected_status = "unknown"
        else:
            expected_status = "authorized"
        if self.status != expected_status:
            raise ValueError("Authorization status does not match its component outcomes.")
        required_consents = [
            value for value in consent_statuses if value != "not_required"
        ]
        if "denied" in required_consents:
            expected_consent: ConsentStatus = "denied"
        elif "unknown" in required_consents:
            expected_consent = "unknown"
        elif "not_requested" in required_consents:
            expected_consent = "not_requested"
        elif required_consents:
            expected_consent = "approved"
        else:
            expected_consent = "not_required"
        if self.consent_status != expected_consent:
            raise ValueError("Aggregate consent status does not match requirement outcomes.")
        _validate_reason_code(self.reason_code)


class PolicyProvider(Protocol):
    """Configured source of operation-level and requirement-level policy."""

    def evaluate_operation_policy(
        self, request: AuthorizationRequest, timeout_seconds: float
    ) -> PolicyDecision: ...

    def evaluate_requirement_policy(
        self,
        request: AuthorizationRequest,
        requirement: AuthorizationRequirement,
        timeout_seconds: float,
    ) -> PolicyDecision: ...


class ConsentProvider(Protocol):
    """Explicit user-consent interaction; it must not execute the operation."""

    def request_consent(
        self,
        request: AuthorizationRequest,
        requirement: AuthorizationRequirement,
        timeout_seconds: float,
    ) -> ConsentDecision: ...


def _validate_reason_code(value: str | None) -> None:
    if value is not None and (
        not isinstance(value, str) or not value or value.strip() != value
    ):
        raise ValueError("reason_code must be a non-empty trimmed string or None.")


def _control_block_reason(request: AuthorizationRequest) -> str | None:
    try:
        view = request.control_view_provider.view()
    except Exception:
        return "control_view_unavailable"
    if not isinstance(view, ExecutionControlView):
        return "control_view_unavailable"
    if view.state == "interrupted" or view.scope != "plan_execution":
        return "interrupted_before_requirement_evaluation"
    return None


def _remaining(deadline: float) -> float:
    return deadline - time.monotonic()


def _unknown_policy(reason: str) -> PolicyDecision:
    return PolicyDecision("unknown", {}, reason)


class AuthorizationEvaluator:
    """Evaluate baseline policy, each requirement, and required consent."""

    def __init__(
        self,
        policy_provider: PolicyProvider,
        consent_provider: ConsentProvider | None = None,
    ) -> None:
        if not callable(getattr(policy_provider, "evaluate_operation_policy", None)):
            raise TypeError("policy_provider must implement operation policy evaluation.")
        if not callable(getattr(policy_provider, "evaluate_requirement_policy", None)):
            raise TypeError("policy_provider must implement requirement policy evaluation.")
        if consent_provider is not None and not callable(
            getattr(consent_provider, "request_consent", None)
        ):
            raise TypeError("consent_provider must implement request_consent().")
        self._policy_provider = policy_provider
        self._consent_provider = consent_provider

    def evaluate(
        self, request: AuthorizationRequest, timeout_seconds: float, *,
        work_runner: WorkAdmissionRunner | None = None,
    ) -> AuthorizationResult:
        if not isinstance(request, AuthorizationRequest):
            raise TypeError("request must be an AuthorizationRequest.")
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)):
            raise TypeError("timeout_seconds must be a positive number.")
        if not math.isfinite(float(timeout_seconds)) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive.")

        deadline = time.monotonic() + float(timeout_seconds)
        operation_decision = _unknown_policy("policy_evaluation_not_completed")
        control_reason = _control_block_reason(request)
        if control_reason is not None:
            operation_decision = _unknown_policy(
                "interrupted_before_policy_evaluation"
                if control_reason.startswith("interrupted")
                else control_reason
            )
        else:
            operation_decision = self._evaluate_operation_policy(request, deadline, work_runner)

        requirement_policy_results: list[
            tuple[AuthorizationRequirement, PolicyDecision]
        ] = []
        for requirement in request.requirements:
            control_reason = _control_block_reason(request)
            if control_reason is not None:
                policy = _unknown_policy(control_reason)
            else:
                policy = self._evaluate_requirement_policy(
                    request, requirement, deadline, work_runner
                )
            requirement_policy_results.append((requirement, policy))

        # Do not begin any consent interaction until every applicable policy
        # check has completed and the whole operation scope is permitted.
        all_policies_permitted = (
            operation_decision.status == "permitted"
            and all(
                policy.status == "permitted"
                for _, policy in requirement_policy_results
            )
        )

        requirement_results: list[AuthorizationRequirementResult] = []
        for requirement, policy in requirement_policy_results:
            consent_status: ConsentStatus
            consent_reason: str | None = None
            if not requirement.consent_required:
                consent_status = "not_required"
            elif not all_policies_permitted:
                consent_status = "not_requested"
                consent_reason = "consent_not_requested_policy_not_permitted"
            else:
                control_reason = _control_block_reason(request)
                if control_reason is not None:
                    consent_status = "unknown"
                    consent_reason = (
                        "interrupted_before_consent_request"
                        if control_reason.startswith("interrupted")
                        else control_reason
                    )
                elif self._consent_provider is None:
                    consent_status = "unknown"
                    consent_reason = "consent_provider_unavailable"
                else:
                    decision = self._request_consent(
                        request, requirement, deadline, work_runner
                    )
                    consent_status = decision.status
                    consent_reason = decision.reason_code

            requirement_results.append(
                AuthorizationRequirementResult(
                    requirement_id=requirement.requirement_id,
                    policy_status=policy.status,
                    consent_status=consent_status,
                    evidence=policy.evidence,
                    reason_code=policy.reason_code or consent_reason,
                )
            )

        status, consent_status, reason = self._aggregate(
            operation_decision, tuple(requirement_results)
        )
        return AuthorizationResult(
            plan_operation_id=request.plan_operation_id,
            operation_id=request.operation_id,
            status=status,
            policy_status=operation_decision.status,
            policy_evidence=operation_decision.evidence,
            consent_status=consent_status,
            requirements=tuple(requirement_results),
            reason_code=operation_decision.reason_code or reason,
        )

    def _evaluate_operation_policy(
        self, request: AuthorizationRequest, deadline: float,
        work_runner: WorkAdmissionRunner | None = None,
    ) -> PolicyDecision:
        remaining = _remaining(deadline)
        if remaining <= 0:
            return _unknown_policy("authorization_timeout")
        try:
            decision = execute_child_work(
                work_runner, "authorization_evaluation",
                f"{request.plan_operation_id}:authorization:operation-policy",
                lambda: self._policy_provider.evaluate_operation_policy(request, remaining),
            )
            if not isinstance(decision, PolicyDecision):
                return _unknown_policy("malformed_operation_policy_result")
            if _remaining(deadline) < 0 and decision.status != "prohibited":
                return _unknown_policy("authorization_timeout")
            return decision
        except WorkAdmissionRejected as exc:
            return _unknown_policy(f"work_admission_{exc.reason}")
        except TimeoutError:
            return _unknown_policy("operation_policy_timeout")
        except Exception:
            return _unknown_policy("operation_policy_error")

    def _evaluate_requirement_policy(
        self,
        request: AuthorizationRequest,
        requirement: AuthorizationRequirement,
        deadline: float,
        work_runner: WorkAdmissionRunner | None = None,
    ) -> PolicyDecision:
        remaining = _remaining(deadline)
        if remaining <= 0:
            return _unknown_policy("authorization_timeout")
        try:
            decision = execute_child_work(
                work_runner, "authorization_evaluation",
                f"{request.plan_operation_id}:authorization:requirement:{requirement.requirement_id}",
                lambda: self._policy_provider.evaluate_requirement_policy(
                    request, requirement, remaining
                ),
            )
            if not isinstance(decision, PolicyDecision):
                return _unknown_policy("malformed_requirement_policy_result")
            if _remaining(deadline) < 0 and decision.status != "prohibited":
                return _unknown_policy("authorization_timeout")
            return decision
        except WorkAdmissionRejected as exc:
            return _unknown_policy(f"work_admission_{exc.reason}")
        except TimeoutError:
            return _unknown_policy("requirement_policy_timeout")
        except Exception:
            return _unknown_policy("requirement_policy_error")

    def _request_consent(
        self,
        request: AuthorizationRequest,
        requirement: AuthorizationRequirement,
        deadline: float,
        work_runner: WorkAdmissionRunner | None = None,
    ) -> ConsentDecision:
        remaining = _remaining(deadline)
        if remaining <= 0:
            return ConsentDecision("unknown", "authorization_timeout")
        try:
            decision = execute_child_work(
                work_runner, "consent",
                f"{request.plan_operation_id}:authorization:consent:{requirement.requirement_id}",
                lambda: self._consent_provider.request_consent(
                    request, requirement, remaining
                ),
            )
            if not isinstance(decision, ConsentDecision):
                return ConsentDecision("unknown", "malformed_consent_result")
            if _remaining(deadline) < 0:
                return ConsentDecision("unknown", "consent_timeout")
            return decision
        except WorkAdmissionRejected as exc:
            return ConsentDecision("unknown", f"work_admission_{exc.reason}")
        except TimeoutError:
            return ConsentDecision("unknown", "consent_timeout")
        except Exception:
            return ConsentDecision("unknown", "consent_interaction_error")

    @staticmethod
    def _aggregate(
        operation_policy: PolicyDecision,
        requirements: tuple[AuthorizationRequirementResult, ...],
    ) -> tuple[AuthorizationStatus, ConsentStatus, str | None]:
        policies = [operation_policy.status] + [
            result.policy_status for result in requirements
        ]
        consents = [result.consent_status for result in requirements]
        if "prohibited" in policies or "denied" in consents:
            status: AuthorizationStatus = "denied"
            reason = "authorization_denied"
        elif "unknown" in policies or "unknown" in consents:
            status = "unknown"
            reason = "authorization_unknown"
        else:
            status = "authorized"
            reason = None

        required_consents = [value for value in consents if value != "not_required"]
        if "denied" in required_consents:
            aggregate_consent: ConsentStatus = "denied"
        elif "unknown" in required_consents:
            aggregate_consent = "unknown"
        elif "not_requested" in required_consents:
            aggregate_consent = "not_requested"
        elif required_consents:
            aggregate_consent = "approved"
        else:
            aggregate_consent = "not_required"
        return status, aggregate_consent, reason
