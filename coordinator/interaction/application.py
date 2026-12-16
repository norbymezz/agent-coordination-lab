"""Composition root for the application interaction service."""

from __future__ import annotations

import math
from coordinator.application import (
    CoordinatorApplicationConfig,
    build_coordinator,
)
from coordinator.catalog_resolver import CatalogResolver
from coordinator.consent import ConsentBroker
from coordinator.context_factory import ContextFactory
from coordinator.interaction.plan_approval import PlanApprovalManager
from coordinator.interaction.request_manager import RequestManager
from coordinator.interaction.run_ownership import RunOwnershipRegistry
from coordinator.interaction.service import ApplicationInteractionService
from coordinator.interaction.session_manager import SessionManager
from coordinator.remote_consent import RemoteConsentProvider
from coordinator.request_interpreter import RequestInterpreter


class InteractionApplication:
    """Own and compose one complete interaction application instance."""

    def __init__(
        self,
        config: CoordinatorApplicationConfig,
        *,
        execution_timeout_seconds: float = 120.0,
    ) -> None:

        self.config = config
        if (
            isinstance(execution_timeout_seconds, bool)
            or not isinstance(execution_timeout_seconds, (int, float))
            or not math.isfinite(execution_timeout_seconds)
            or execution_timeout_seconds <= 0
        ):
            raise ValueError(
                "execution_timeout_seconds must be a positive finite number."
            )
        # In-memory interaction state.
        self.session_manager = SessionManager()
        self.request_manager = RequestManager(self.session_manager)
        self.run_ownership = RunOwnershipRegistry()
        self.consent_broker = ConsentBroker()
        self.plan_approval_manager = PlanApprovalManager()

        # Remote consent is associated with the owning interaction session.
        self.consent_provider = RemoteConsentProvider(
            broker=self.consent_broker,
            owner_session_resolver=self.run_ownership.resolve,
        )

        # One Coordinator instance for the lifetime of this application.
        self.coordinator = build_coordinator(
            config,
            consent_provider=self.consent_provider,
        )

        self.context_factory = ContextFactory(config)

        self.interaction_service = ApplicationInteractionService(
            request_manager=self.request_manager,
            request_interpreter=RequestInterpreter(),
            catalog_resolver=CatalogResolver(),
            plan_approval_manager=self.plan_approval_manager,
            coordinator=self.coordinator,
            context_factory=self.context_factory,
            run_ownership=self.run_ownership,
            execution_timeout_seconds=execution_timeout_seconds,
        )

    def shutdown(self, *, wait: bool = True) -> None:
        """Shut down the Coordinator owned by this application."""
        self.coordinator.shutdown(wait=wait)
