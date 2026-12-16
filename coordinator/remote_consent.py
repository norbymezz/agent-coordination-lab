"""Remote consent provider backed by an in-memory ConsentBroker."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from coordinator.authorization import (
    AuthorizationRequest,
    ConsentDecision,
    ConsentProvider,
)
from coordinator.catalog import AuthorizationRequirement
from coordinator.consent import ConsentBroker, ConsentEffectView
from coordinator.execution_control import ExecutionControlView


OwnerSessionResolver = Callable[[str], str]


class RemoteConsentProvider(ConsentProvider):
    """Wait for remote consent while monitoring execution control."""

    def __init__(
        self,
        *,
        broker: ConsentBroker,
        owner_session_resolver: OwnerSessionResolver,
        poll_interval_seconds: float = 0.25,
    ) -> None:
        if not isinstance(broker, ConsentBroker):
            raise TypeError("broker must be a ConsentBroker.")
        if not callable(owner_session_resolver):
            raise TypeError("owner_session_resolver must be callable.")
        self._validate_positive_finite(
            poll_interval_seconds, "poll_interval_seconds"
        )

        self._broker = broker
        self._owner_session_resolver = owner_session_resolver
        self._poll_interval_seconds = float(poll_interval_seconds)

    def request_consent(
        self,
        request: AuthorizationRequest,
        requirement: AuthorizationRequirement,
        timeout_seconds: float,
    ) -> ConsentDecision:
        if not isinstance(request, AuthorizationRequest):
            raise TypeError("request must be an AuthorizationRequest.")
        if not isinstance(requirement, AuthorizationRequirement):
            raise TypeError(
                "requirement must be an AuthorizationRequirement."
            )
        self._validate_positive_finite(timeout_seconds, "timeout_seconds")

        try:
            initial_view = request.control_view_provider.view()
        except Exception:
            return ConsentDecision("unknown", "control_view_unavailable")

        reason = self._control_block_reason(initial_view, None)
        if reason is not None:
            return ConsentDecision("unknown", reason)

        run_id = initial_view.run_id

        try:
            owner_session_id = self._owner_session_resolver(run_id)
        except Exception:
            return ConsentDecision("unknown", "consent_owner_unavailable")

        if not isinstance(owner_session_id, str) or not owner_session_id.strip():
            return ConsentDecision("unknown", "consent_owner_unavailable")

        effects = tuple(
            ConsentEffectView.from_definition(effect)
            for effect in (
                request.effects.state_changes
                + request.effects.resource_changes
                + request.effects.external_effects
            )
        )

        prompt = self._broker.open_request(
            owner_session_id=owner_session_id,
            run_id=run_id,
            plan_operation_id=request.plan_operation_id,
            operation_id=request.operation_id,
            requirement_id=requirement.requirement_id,
            requirement_description=requirement.description,
            effects=effects,
            timeout_seconds=float(timeout_seconds),
        )

        deadline = time.monotonic() + float(timeout_seconds)

        while True:
            try:
                view = request.control_view_provider.view()
            except Exception:
                self._broker.mark_unavailable(prompt.consent_request_id)
                return ConsentDecision(
                    "unknown", "control_view_unavailable"
                )

            reason = self._control_block_reason(view, run_id)
            if reason is not None:
                self._broker.mark_unavailable(prompt.consent_request_id)
                return ConsentDecision("unknown", reason)

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return ConsentDecision("unknown", "consent_timeout")

            decision = self._broker.wait_for_decision(
                prompt.consent_request_id,
                min(self._poll_interval_seconds, remaining),
            )

            if decision.reason_code == "consent_wait_timeout":
                continue

            # Recheck control before accepting either approval or denial.
            try:
                final_view = request.control_view_provider.view()
            except Exception:
                return ConsentDecision(
                    "unknown", "control_view_unavailable"
                )

            reason = self._control_block_reason(final_view, run_id)
            if reason is not None:
                return ConsentDecision("unknown", reason)

            return decision

    @staticmethod
    def _control_block_reason(
        view: object,
        expected_run_id: str | None,
    ) -> str | None:
        if not isinstance(view, ExecutionControlView):
            return "control_view_unavailable"

        if expected_run_id is not None and view.run_id != expected_run_id:
            return "control_view_mismatch"

        if view.state != "active" or view.scope != "plan_execution":
            return "execution_control_blocked"

        return None

    @staticmethod
    def _validate_positive_finite(value: float, name: str) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{name} must be a positive finite number.")
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"{name} must be a positive finite number.")
