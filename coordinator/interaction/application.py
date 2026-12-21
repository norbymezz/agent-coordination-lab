"""Composition root for the application interaction service."""

from __future__ import annotations

import math
from coordinator.application import (
    CoordinatorApplicationConfig,
    build_coordinator,
)
from coordinator.catalog_resolver import CatalogResolver, POWERPOINT_FROM_TEXT_GOAL
from coordinator.consent import ConsentBroker
from coordinator.context_factory import ContextFactory
from coordinator.filesystem_resolution import (
    FileSystemInformationResolver,
    FileSystemResourceProvider,
)
from coordinator.information_resolution import (
    GoalDefinition,
    GoalParameterBinding,
    InformationRequirement,
)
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

        # Validate and prepare filesystem access before starting Coordinator workers.
        self.filesystem_resource_provider = FileSystemResourceProvider(
            config.filesystem_allowed_roots
        )
        self.information_resolver = FileSystemInformationResolver(
            self.filesystem_resource_provider
        )

        # One Coordinator instance for the lifetime of this application.
        self.coordinator = build_coordinator(
            config,
            consent_provider=self.consent_provider,
        )

        self.context_factory = ContextFactory(config)

        # Activate goal-level resource discovery only when roots are explicitly enabled.
        # With no roots, preserve the existing parameter-resolution interaction flow.
        self.goal_definitions = None
        self.information_resolver = None
        if config.filesystem_allowed_roots:
            source_requirement = InformationRequirement(
                requirement_id="source-file",
                description="archivo de texto de origen",
                kind="file",
                constraints={"extensions": (".txt",)},
            )
            self.goal_definitions = {
                POWERPOINT_FROM_TEXT_GOAL: GoalDefinition(
                    goal_id=POWERPOINT_FROM_TEXT_GOAL,
                    description="Crear una diapositiva a partir de un archivo de texto",
                    information_requirements=(source_requirement,),
                    parameter_bindings=(
                        GoalParameterBinding(
                            requirement_id="source-file",
                            operation_id="extract_slide_content",
                            parameter_name="input_path",
                        ),
                    ),
                )
            }
            self.information_resolver = FileSystemInformationResolver(
                self.filesystem_resource_provider
            )

        self.interaction_service = ApplicationInteractionService(
            request_manager=self.request_manager,
            request_interpreter=RequestInterpreter(),
            catalog_resolver=CatalogResolver(),
            plan_approval_manager=self.plan_approval_manager,
            coordinator=self.coordinator,
            context_factory=self.context_factory,
            run_ownership=self.run_ownership,
            execution_timeout_seconds=execution_timeout_seconds,
            goal_definitions=self.goal_definitions,
            information_resolver=self.information_resolver,
        )

    def shutdown(self, *, wait: bool = True) -> None:
        """Shut down the Coordinator owned by this application."""
        self.coordinator.shutdown(wait=wait)
