"""Application composition root for the initial desktop-control workflow."""

from __future__ import annotations

import math
from dataclasses import dataclass

from coordinator.adapters.http import HttpAgentAdapter
from coordinator.authorization import AuthorizationEvaluator, ConsentProvider
from coordinator.conditions import ConditionEvaluator
from coordinator.coordinator import Coordinator
from coordinator.implementations.fixed_http_agent_workflow import (
    build_fixed_http_agent_workflow_definition,
)
from coordinator.implementations.registry import Registry
from coordinator.local_providers import (
    ConsoleConsentProvider,
    HttpVerificationProvider,
    LocalPolicyProvider,
    WindowsConditionCheckers,
)
from coordinator.verification import VerificationEvaluator


@dataclass(frozen=True, slots=True)
class CoordinatorApplicationConfig:
    """Configuration shared by one application instance."""

    content_agent_url: str
    powerpoint_agent_url: str
    verification_agent_url: str
    implementation_priority: int = 100
    follow_up_duration_seconds: float = 5.0
    max_workers: int = 4
    filesystem_allowed_roots: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "content_agent_url",
            "powerpoint_agent_url",
            "verification_agent_url",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string.")
            object.__setattr__(self, name, value.strip().rstrip("/"))

        if type(self.implementation_priority) is not int:
            raise TypeError("implementation_priority must be an integer.")

        duration = self.follow_up_duration_seconds
        if (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not math.isfinite(duration)
            or duration <= 0
        ):
            raise ValueError(
                "follow_up_duration_seconds must be a positive finite number."
            )

        if (
            isinstance(self.max_workers, bool)
            or not isinstance(self.max_workers, int)
            or self.max_workers < 1
        ):
            raise ValueError("max_workers must be a positive integer.")

        if isinstance(self.filesystem_allowed_roots, str):
            raise TypeError(
                "filesystem_allowed_roots must be a sequence of directory paths, not a string."
            )
        roots = tuple(self.filesystem_allowed_roots)
        if not all(isinstance(root, str) and root.strip() for root in roots):
            raise ValueError(
                "filesystem_allowed_roots must contain non-empty path strings."
            )
        object.__setattr__(
            self,
            "filesystem_allowed_roots",
            tuple(root.strip() for root in roots),
        )


def build_coordinator(
    config: CoordinatorApplicationConfig,
    *,
    consent_provider: ConsentProvider | None = None,
) -> Coordinator:
    """Build one reusable Coordinator and all its shared collaborators."""

    if not isinstance(config, CoordinatorApplicationConfig):
        raise TypeError("config must be a CoordinatorApplicationConfig.")

    if consent_provider is None:
        consent_provider = ConsoleConsentProvider()
    elif not callable(getattr(consent_provider, "request_consent", None)):
        raise TypeError(
            "consent_provider must provide a callable request_consent method."
        )

    # One transport instance is shared by invocation, availability and verification.
    adapter = HttpAgentAdapter()

    policy_provider = LocalPolicyProvider()
    condition_checkers = WindowsConditionCheckers().build()
    verification_provider = HttpVerificationProvider(
        config.verification_agent_url,
        adapter=adapter,
    )

    authorization_evaluator = AuthorizationEvaluator(
        policy_provider,
        consent_provider,
    )
    condition_evaluator = ConditionEvaluator(condition_checkers)
    verification_evaluator = VerificationEvaluator(verification_provider)

    implementation = build_fixed_http_agent_workflow_definition(
        priority=config.implementation_priority,
        adapter=adapter,
    )
    registry = Registry((implementation,))

    return Coordinator(
        authorization_evaluator=authorization_evaluator,
        condition_evaluator=condition_evaluator,
        verification_evaluator=verification_evaluator,
        registry=registry,
        follow_up_duration_seconds=config.follow_up_duration_seconds,
        max_workers=config.max_workers,
    )
